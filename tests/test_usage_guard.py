"""Gateway guard behavior with Redis-compatible atomic scripts."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import fakeredis
import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from wattweave_energy_agent.context import AgentRuntimeContext
from wattweave_energy_agent.usage_guard import ModelUsage, UsageGuard, UsageLimits


def _context(user: str = "u1", plant: str = "p1") -> AgentRuntimeContext:
    return AgentRuntimeContext(user_id=user, plant_id=plant, timezone="Asia/Shanghai")


@pytest.fixture
def guard_factory(monkeypatch: pytest.MonkeyPatch) -> Callable[..., UsageGuard]:
    def make_guard(
        now: datetime | Callable[[], datetime], limits: UsageLimits | None = None
    ) -> UsageGuard:
        clock = now if callable(now) else lambda: now
        # Redis EXPIREAT and the Guard's month/rate calculations share one test clock.
        # Replace this module reference only; do not change the process wall clock.
        monkeypatch.setattr(
            "fakeredis._basefakesocket.time",
            SimpleNamespace(time=lambda: clock().timestamp()),
        )
        return UsageGuard(fakeredis.FakeRedis(), limits, clock)

    return make_guard


def _answer(usage: ModelUsage) -> dict[str, str]:
    message = AIMessage(
        content="已回答",
        usage_metadata={
            "input_tokens": 1000, "output_tokens": 100,
            "total_tokens": 1100, "input_token_details": {"cache_read": 500},
        },
    )
    usage.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]]))
    return {"message": "已回答"}


def test_usage_cost_and_same_request_idempotency(guard_factory: Callable[..., UsageGuard]) -> None:
    guard = guard_factory(datetime(2026, 9, 29, tzinfo=UTC))
    first = guard.run(_context(), "r1", _answer)
    assert first.code == "OK"
    assert guard.run(_context("u2"), "r1", lambda _: {"message": "重复执行"}) == first
    keys = list(guard.redis.scan_iter("*:cost_micro_usd"))
    assert len(keys) == 1
    assert guard.redis.get(keys[0]) == b"2100"  # $0.0021: 500 normal + 500 cached + 100 output


def test_title_usage_is_charged_once_without_request_count(
    guard_factory: Callable[..., UsageGuard],
) -> None:
    guard = guard_factory(datetime(2026, 9, 29, tzinfo=UTC))
    usage = ModelUsage()
    _answer(usage)
    guard.record_title_usage(_context(), "thread-1", usage)
    guard.record_title_usage(_context(), "thread-1", usage)
    cost_key = next(guard.redis.scan_iter("*:cost_micro_usd"))
    assert guard.redis.get(cost_key) == b"116"
    assert list(guard.redis.scan_iter("*:count")) == []


def test_monthly_limit_is_shared_by_plant_and_resets_locally(
    guard_factory: Callable[..., UsageGuard],
) -> None:
    now = datetime(2026, 9, 30, 15, 59, tzinfo=UTC)
    mutable = [now]
    guard = guard_factory(lambda: mutable[0], UsageLimits(monthly_requests=1))
    assert guard.run(_context("u1"), "r1", _answer).code == "OK"
    denied = guard.run(_context("u2"), "r2", _answer)
    assert denied.code == "MONTHLY_LIMITED"
    assert denied.retry_at == datetime(2026, 9, 30, 16, tzinfo=UTC)
    mutable[0] += timedelta(minutes=2)
    assert guard.run(_context("u2"), "r2", _answer).code == "OK"


def test_rate_limit_and_failure_refund(guard_factory: Callable[..., UsageGuard]) -> None:
    guard = guard_factory(
        datetime(2026, 9, 29, tzinfo=UTC),
        UsageLimits(monthly_requests=1, requests_per_minute=1),
    )
    assert guard.run(_context(), "r1", lambda _: {}).code == "NO_ANSWER"
    assert guard.run(_context(), "r1", _answer).code == "NO_ANSWER"
    assert guard.run(_context(), "r2", _answer).code == "RATE_LIMITED"
    count_key = next(guard.redis.scan_iter("*:count"))
    assert guard.redis.get(count_key) == b"0"


def test_cost_line_stops_next_request(guard_factory: Callable[..., UsageGuard]) -> None:
    guard = guard_factory(
        datetime(2026, 9, 29, tzinfo=UTC),
        UsageLimits(monthly_usd=Decimal("0.002")),
    )
    assert guard.run(_context(), "r1", _answer).code == "OK"
    assert guard.run(_context(), "r2", _answer).code == "COST_LIMITED"


def test_running_retry_does_not_invoke_twice(guard_factory: Callable[..., UsageGuard]) -> None:
    guard = guard_factory(datetime(2026, 9, 29, tzinfo=UTC))

    def nested(usage: ModelUsage) -> dict[str, str]:
        assert guard.run(_context(), "r1", _answer).code == "IN_PROGRESS"
        return _answer(usage)

    assert guard.run(_context(), "r1", nested).code == "OK"


def test_missing_model_usage_estimates_cost_and_allows_next_request(
    guard_factory: Callable[..., UsageGuard],
) -> None:
    guard = guard_factory(datetime(2026, 9, 29, tzinfo=UTC))

    def unpriced(usage: ModelUsage) -> dict[str, str]:
        usage.on_llm_end(LLMResult(generations=[[ChatGeneration(message=AIMessage(content="ok"))]]))
        return {"message": "ok"}

    assert guard.run(_context(), "r1", unpriced).code == "OK"
    assert guard.run(_context(), "r2", _answer).code == "OK"
    assert list(guard.redis.scan_iter("*:cost_unverified")) == []


def test_status_warns_at_eighty_percent_but_not_after_limit(
    guard_factory: Callable[..., UsageGuard],
) -> None:
    guard = guard_factory(
        datetime(2026, 9, 29, tzinfo=UTC),
        UsageLimits(monthly_requests=5),
    )
    for i in range(3):
        guard.run(_context(), f"r{i}", _answer)
    assert guard.status(_context())["nearLimit"] is False
    guard.run(_context(), "r3", _answer)
    assert guard.status(_context())["nearLimit"] is True
    guard.run(_context(), "r4", _answer)
    assert guard.status(_context())["nearLimit"] is False


def test_uncertain_call_charges_its_estimate_once_and_keeps_actual_cost() -> None:
    from uuid import uuid4

    from langchain_core.messages import HumanMessage

    usage = ModelUsage()
    _answer(usage)
    run_id = uuid4()
    usage.on_chat_model_start({}, [[HumanMessage(content="用电量")]], run_id=run_id,
                             invocation_params={"max_completion_tokens": 100,
                                                "tools": [{"name": "snapshot"}]})
    expected_input = usage.pending[run_id][0]
    usage.on_llm_error(TimeoutError(), run_id=run_id)
    assert usage.cost_micro_usd(UsageLimits()) == 2100 + expected_input * 2 + 1000
    assert usage.cost_micro_usd(UsageLimits()) == 2100 + expected_input * 2 + 1000
    assert usage.estimated_output_tokens == 100


def test_explicit_refusal_does_not_charge_but_partial_generation_does() -> None:
    from uuid import uuid4

    import httpx
    from langchain_core.messages import HumanMessage
    from langchain_openai.chat_models.base import OpenAIRateLimitError

    error = OpenAIRateLimitError(
        "quota exhausted", response=httpx.Response(429, request=httpx.Request("POST", "http://test")),
        body={"code": "model_cooldown", "last_upstream_error": "usage_limit_reached"},
    )
    usage = ModelUsage()
    for partial in (False, True):
        run_id = uuid4()
        usage.on_chat_model_start({}, [[HumanMessage(content="test")]], run_id=run_id,
                                 invocation_params={"max_completion_tokens": 80})
        if partial:
            usage.on_llm_new_token("hello", run_id=run_id)
        usage.on_llm_error(error, run_id=run_id)
        if not partial:
            assert usage.cost_micro_usd(UsageLimits()) == 0
            assert usage.unpriced_usage is False
    assert usage.estimated_output_tokens == 80
    assert usage.unpriced_usage is True


def test_cancelled_call_and_missing_usage_are_estimated_without_month_lock(
    guard_factory: Callable[..., UsageGuard],
) -> None:
    from uuid import uuid4

    from langchain_core.messages import HumanMessage

    guard = guard_factory(datetime(2026, 9, 29, tzinfo=UTC))
    usage = ModelUsage(max_output_tokens=80)
    usage.on_chat_model_start({}, [[HumanMessage(content="test")]], run_id=uuid4())
    # Cancellation without terminal callback still incurs one conservative estimate.
    guard.record_title_usage(_context(), "cancelled", usage)
    assert usage.estimated_output_tokens == 80
    assert list(guard.redis.scan_iter("*:cost_unverified")) == []
    assert guard.run(_context(), "next", _answer).code == "OK"


def test_missing_usage_uses_recorded_input_and_output_limit() -> None:
    from uuid import uuid4

    from langchain_core.messages import HumanMessage

    usage = ModelUsage()
    run_id = uuid4()
    usage.on_chat_model_start({}, [[HumanMessage(content="question")]], run_id=run_id,
                             invocation_params={"max_completion_tokens": 12})
    inputs = usage.pending[run_id][0]
    usage.on_llm_end(LLMResult(generations=[[ChatGeneration(message=AIMessage(content="ok"))]]),
                     run_id=run_id)
    assert usage.cost_micro_usd(UsageLimits()) == inputs * 2 + 120


def test_model_pricing_registry_and_unknown_model() -> None:
    import pytest

    old = UsageLimits.for_model("gpt-6-sol", monthly_requests=7)
    new = UsageLimits.for_model("gpt-6.1-sol", monthly_requests=7)
    assert old.monthly_requests == new.monthly_requests == 7
    assert old.cached_input_per_million_usd == Decimal("0.2")
    assert new.cached_input_per_million_usd == Decimal("0.1")
    with pytest.raises(ValueError, match="No usage pricing"):
        UsageLimits.for_model("unknown-model")


def test_sol61_cache_write_and_per_call_long_context_pricing() -> None:
    usage = ModelUsage()
    for tokens in (272000, 272001):
        message = AIMessage(content="ok", usage_metadata={
            "input_tokens": tokens, "output_tokens": 100, "total_tokens": tokens + 100,
            "input_token_details": {"cache_read": 1000, "cache_creation": 2000},
        })
        usage.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]]))
    # First call standard; second call 2x input/cache and 1.5x output.
    assert usage.cost_micro_usd(UsageLimits.for_model("gpt-6.1-sol")) == 1631804


def test_restart_recovery_preserves_reservation_and_expiry(guard_factory) -> None:
    now = [datetime(2026, 9, 29, tzinfo=UTC)]
    guard = guard_factory(lambda: now[0], UsageLimits(monthly_requests=1))
    first = guard.admit(_context(), "recover")
    assert first.ticket is not None
    guard.redis.set("wattweave:usage:legacy:request:old", "RUNNING", ex=172800)
    guard.redis.set("unrelated", "RUNNING")
    ttl = guard.redis.ttl(first.ticket.request_key)
    assert guard.recover_interrupted() == 1
    assert guard.recover_interrupted() == 0
    assert guard.redis.get("wattweave:usage:legacy:request:old") == b"RUNNING"
    assert guard.redis.get("unrelated") == b"RUNNING"
    now[0] += timedelta(minutes=2)
    retry = guard.admit(_context(), "recover")
    assert retry.ticket is not None
    assert guard.admit(_context(), "recover").result.code == "IN_PROGRESS"
    assert guard.status(_context())["used"] == 1
    usage = ModelUsage()
    answer = _answer(usage)
    guard.finish(retry.ticket, usage, answer, success=True)
    guard.finish(retry.ticket, usage, None, success=False)
    assert guard.status(_context())["used"] == 1
    assert guard.redis.ttl(first.ticket.request_key) <= ttl - 120
    assert guard.run(_context(), "recover", _answer).code == "OK"
    assert guard.recover_interrupted() == 0


@pytest.mark.parametrize("expire_count", [False, True])
def test_recovered_failure_refunds_original_month_only(guard_factory, expire_count) -> None:
    now = [datetime(2026, 9, 30, 15, 59, tzinfo=UTC)]
    guard = guard_factory(lambda: now[0])
    original = guard.admit(_context(), "cross-month")
    assert original.ticket is not None
    guard.recover_interrupted()
    now[0] += timedelta(minutes=2)
    if expire_count:
        guard.redis.delete(original.ticket.count_key)
    retry = guard.admit(_context(), "cross-month")
    assert retry.ticket is not None
    assert retry.ticket.count_key == original.ticket.count_key
    assert guard.status(_context())["used"] == 0
    usage = ModelUsage()
    _answer(usage)
    guard.finish(retry.ticket, usage, None, success=False)
    guard.finish(retry.ticket, usage, None, success=False)
    assert guard.redis.get(original.ticket.count_key) == (None if expire_count else b"0")
    assert guard.redis.get(retry.ticket.cost_key) == b"2100"
    assert ":2026-10:" in retry.ticket.cost_key


def test_recovery_still_checks_rate_and_cost(guard_factory) -> None:
    now = [datetime(2026, 9, 29, tzinfo=UTC)]
    guard = guard_factory(lambda: now[0], UsageLimits(requests_per_minute=1))
    original = guard.admit(_context(), "recover")
    assert original.ticket is not None
    guard.recover_interrupted()
    assert guard.admit(_context(), "recover").result.code == "RATE_LIMITED"
    now[0] += timedelta(minutes=2)
    guard.redis.set(original.ticket.cost_key, 20_000_000)
    assert guard.admit(_context(), "recover").result.code == "COST_LIMITED"


def test_title_retries_are_charged_per_attempt_idempotently(guard_factory):
    guard = guard_factory(datetime(2026, 9, 29, tzinfo=UTC))
    usage = ModelUsage()
    _answer(usage)
    guard.record_title_usage(_context(), "thread", usage, attempt_id="first")
    guard.record_title_usage(_context(), "thread", usage, attempt_id="first")
    guard.record_title_usage(_context(), "thread", usage, attempt_id="second")
    cost_key = next(guard.redis.scan_iter("*:cost_micro_usd"))
    assert guard.redis.get(cost_key) == b"232"
    assert list(guard.redis.scan_iter("*:count")) == []
