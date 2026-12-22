"""Gateway-side, model-invisible admission and cost accounting for Agent turns."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage, message_to_dict
from langchain_core.outputs import LLMResult
from openai import RateLimitError
from redis import Redis

from wattweave_energy_agent.context import AgentRuntimeContext

_ADMIT = """
local existing = redis.call('GET', KEYS[1])
local record = nil
if existing then
  if string.sub(existing, 1, 1) == '{' then record = cjson.decode(existing) end
  if not record or record.version ~= 1 or record.state ~= 'INTERRUPTED' then
    if record and record.state == 'RUNNING' then return {'EXISTING', 'RUNNING'} end
    return {'EXISTING', existing}
  end
end
local now = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now - 60)
local recent = redis.call('ZCARD', KEYS[2])
if recent >= tonumber(ARGV[2]) then
  local oldest = redis.call('ZRANGE', KEYS[2], 0, 0, 'WITHSCORES')
  return {'RATE_LIMITED', tostring(tonumber(oldest[2]) + 60)}
end
if not record and tonumber(redis.call('GET', KEYS[3]) or '0') >= tonumber(ARGV[3]) then
  return {'MONTHLY_LIMITED', ARGV[5]}
end
if tonumber(redis.call('GET', KEYS[4]) or '0') >= tonumber(ARGV[4]) then
  return {'COST_LIMITED', ARGV[5]}
end
if record then
  record.state = 'RUNNING'
  redis.call('SET', KEYS[1], cjson.encode(record), 'KEEPTTL')
else
  record = {version=1, state='RUNNING', count_key=KEYS[3]}
  redis.call('SET', KEYS[1], cjson.encode(record), 'EX', 172800)
end
redis.call('ZADD', KEYS[2], now, ARGV[6])
redis.call('EXPIRE', KEYS[2], 61)
if not existing then
  redis.call('INCR', KEYS[3])
  redis.call('EXPIREAT', KEYS[3], tonumber(ARGV[5]) + 86400)
end
return {'ADMITTED', record.count_key}
"""

_FINISH = """
local existing = redis.call('GET', KEYS[1])
if not existing or string.sub(existing, 1, 1) ~= '{' then return 0 end
local record = cjson.decode(existing)
if record.version ~= 1 or record.state ~= 'RUNNING' then return 0 end
redis.call('SET', KEYS[1], ARGV[1], 'KEEPTTL')
redis.call('INCRBY', KEYS[2], tonumber(ARGV[2]))
redis.call('EXPIREAT', KEYS[2], tonumber(ARGV[4]) + 86400)
if ARGV[3] == '0' and tonumber(redis.call('GET', KEYS[3]) or '0') > 0 then
  redis.call('DECR', KEYS[3])
end
return 1
"""


@dataclass(frozen=True)
class UsageLimits:
    monthly_requests: int = 300
    requests_per_minute: int = 5
    monthly_usd: Decimal = Decimal("20")
    input_per_million_usd: Decimal = Decimal("2")
    cached_input_per_million_usd: Decimal = Decimal("0.2")
    output_per_million_usd: Decimal = Decimal("10")
    cache_write_per_million_usd: Decimal = Decimal("2")
    long_context_threshold: int | None = None

    @classmethod
    def for_model(
        cls, model: str, *, monthly_requests: int = 300,
        requests_per_minute: int = 5, monthly_usd: Decimal = Decimal("20"),
    ) -> UsageLimits:
        """Resolve standard text pricing; never silently price an unknown model."""
        prices = {
            "gpt-6-sol": ("2", "0.2", "10", "2", None),
            # https://developers.openai.com/api/docs/models/gpt-6.1-sol
            "gpt-6.1-sol": ("2", "0.1", "10", "2.5", 272000),
        }
        if model not in prices:
            raise ValueError(f"No usage pricing configured for model {model!r}")
        inp, cache, out, write, threshold = prices[model]
        return cls(
            monthly_requests=monthly_requests, requests_per_minute=requests_per_minute,
            monthly_usd=monthly_usd, input_per_million_usd=Decimal(inp),
            cached_input_per_million_usd=Decimal(cache),
            output_per_million_usd=Decimal(out),
            cache_write_per_million_usd=Decimal(write), long_context_threshold=threshold,
        )


@dataclass(frozen=True)
class GuardResult:
    code: str
    response: dict[str, Any] | None = None
    retry_at: datetime | None = None


@dataclass(frozen=True)
class UsageTicket:
    request_key: str
    count_key: str
    cost_key: str
    unknown_key: str
    reset_epoch: int


@dataclass(frozen=True)
class Admission:
    result: GuardResult
    ticket: UsageTicket | None = None


def is_model_refusal(error: BaseException) -> bool:
    """A structured HTTP 429 is a refusal, unless output has already begun."""
    return isinstance(error, RateLimitError) and error.status_code == 429


class ModelUsage(BaseCallbackHandler):
    """Count all observable model calls in one user turn, including failed turns."""

    def __init__(self, max_output_tokens: int = 8192) -> None:
        self.max_output_tokens = max_output_tokens
        self.pending: dict[Any, tuple[int, int]] = {}
        self.started_output: set[Any] = set()
        self.estimated_input_tokens = 0
        self.estimated_output_tokens = 0
        self.input_tokens = 0
        self.cached_input_tokens = 0
        self.output_tokens = 0
        self.calls: list[tuple[int, int, int, int]] = []
        self.model_calls = 0
        self.unpriced_usage = False

    def on_chat_model_start(
        self, serialized: dict[str, Any], messages: list[list[BaseMessage]],
        **kwargs: Any,
    ) -> None:
        params = kwargs.get("invocation_params") or {}
        # UTF-8 bytes deliberately overestimate normal text tokenization and
        # include message envelopes and tool schemas. This is an estimate,
        # not a provider-guaranteed invoice ceiling.
        data = {"messages": [[message_to_dict(m) for m in batch] for batch in messages],
                "tools": params.get("tools", []),
                "functions": params.get("functions", [])}
        size = len(json.dumps(data, ensure_ascii=False, default=str).encode())
        output = (params.get("max_completion_tokens") or params.get("max_tokens")
                  or params.get("max_output_tokens") or self.max_output_tokens)
        self.pending[kwargs.get("run_id")] = ((size * 11 + 9) // 10, int(output))

    def on_llm_new_token(self, token: str | list[str | dict[str, Any]], **kwargs: Any) -> None:
        self.started_output.add(kwargs.get("run_id"))

    def _estimate(self, run_id: Any) -> None:
        inputs, outputs = self.pending.pop(run_id, (0, self.max_output_tokens))
        self.estimated_input_tokens += inputs
        self.estimated_output_tokens += outputs
        self.unpriced_usage = True

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        self.model_calls += 1
        generations = response.generations
        generation = generations[0][0] if len(generations) == 1 and generations[0] else None
        message = getattr(generation, "message", None)
        usage = getattr(message, "usage_metadata", None)
        if not usage:
            self._estimate(kwargs.get("run_id"))
            self.started_output.discard(kwargs.get("run_id"))
            return
        self.pending.pop(kwargs.get("run_id"), None)
        self.started_output.discard(kwargs.get("run_id"))
        self.input_tokens += int(usage["input_tokens"])
        self.output_tokens += int(usage["output_tokens"])
        cached = (usage.get("input_token_details") or {}).get("cache_read")
        if cached is not None:
            self.cached_input_tokens += int(cached)
        inputs = int(usage["input_tokens"])
        cached_read = min(int(cached or 0), inputs)
        writes = min(int((usage.get("input_token_details") or {}).get("cache_creation") or 0),
                     inputs - cached_read)
        self.calls.append((inputs, cached_read, writes, int(usage["output_tokens"])))

    def on_llm_error(self, error: BaseException, **kwargs: Any) -> None:
        self.model_calls += 1
        run_id = kwargs.get("run_id")
        if is_model_refusal(error) and run_id not in self.started_output:
            self.pending.pop(run_id, None)
        else:
            self._estimate(run_id)
        self.started_output.discard(run_id)

    def cost_micro_usd(self, limits: UsageLimits) -> int:
        # A cancelled stream may never dispatch an end/error callback.
        for run_id in list(self.pending):
            self._estimate(run_id)
        cost = Decimal("0")
        for inputs, cached, writes, outputs in self.calls:
            long = (limits.long_context_threshold is not None
                    and inputs > limits.long_context_threshold)
            input_multiplier = Decimal("2") if long else Decimal("1")
            output_multiplier = Decimal("1.5") if long else Decimal("1")
            cost += (
                ((inputs - cached - writes) * limits.input_per_million_usd
                 + cached * limits.cached_input_per_million_usd
                 + writes * limits.cache_write_per_million_usd) * input_multiplier
                + outputs * limits.output_per_million_usd * output_multiplier
            )
        # Unknown usage is conservative: long-context rates when the model has them,
        # and the highest input/cache-write rate because cache composition is unknown.
        cost += (
            self.estimated_input_tokens
            * max(limits.input_per_million_usd, limits.cache_write_per_million_usd)
            * (2 if limits.long_context_threshold is not None else 1)
            + self.estimated_output_tokens * limits.output_per_million_usd
            * (Decimal("1.5") if limits.long_context_threshold is not None else 1)
        )
        return int(cost.to_integral_value(rounding=ROUND_CEILING))


class UsageGuard:
    """Reusable gateway component; the caller supplies authentication and Agent invocation."""

    def __init__(
        self,
        redis: Redis,
        limits: UsageLimits | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.redis = redis
        self.limits = limits or UsageLimits()
        self.clock = clock

    def recover_interrupted(self) -> int:
        """Recover new-format requests before admitting traffic on a single instance."""
        recovered = 0
        for key in self.redis.scan_iter(match="wattweave:usage:*:request:*", count=100):
            recovered += int(self.redis.eval("""
                local value = redis.call('GET', KEYS[1])
                if not value or string.sub(value, 1, 1) ~= '{' then return 0 end
                local record = cjson.decode(value)
                if record.version ~= 1 or record.state ~= 'RUNNING' then return 0 end
                record.state = 'INTERRUPTED'
                redis.call('SET', KEYS[1], cjson.encode(record), 'KEEPTTL')
                return 1
            """, 1, key))
        return recovered

    def admit(self, context: AgentRuntimeContext, request_id: str) -> Admission:
        """Atomically reserve one request before starting a streamed or plain run."""
        if not request_id:
            raise ValueError("request_id is required")
        now = self.clock()
        if now.tzinfo is None:
            raise ValueError("clock must return an aware datetime")
        local = now.astimezone(ZoneInfo(context.timezone))
        next_month = (local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                      + timedelta(days=32)).replace(day=1)
        reset = int(next_month.timestamp())
        plant = hashlib.sha256(context.plant_id.encode()).hexdigest()
        request = hashlib.sha256(request_id.encode()).hexdigest()
        prefix = f"wattweave:usage:{plant}"
        request_key = f"{prefix}:request:{request}"
        minute_key = f"{prefix}:minute"
        month_key = f"{prefix}:{local.year:04d}-{local.month:02d}"
        count_key, cost_key = f"{month_key}:count", f"{month_key}:cost_micro_usd"
        unknown_key = f"{month_key}:cost_unverified"
        result = self.redis.eval(
            _ADMIT, 5, request_key, minute_key, count_key, cost_key, unknown_key,
            str(now.timestamp()), self.limits.requests_per_minute,
            self.limits.monthly_requests, int(self.limits.monthly_usd * 1_000_000),
            reset, request,
        )
        code, detail = (part.decode() if isinstance(part, bytes) else str(part) for part in result)
        if code == "EXISTING":
            if detail == "RUNNING":
                return Admission(GuardResult("IN_PROGRESS"))
            saved = json.loads(detail)
            return Admission(GuardResult(saved["code"], saved.get("response")))
        if code != "ADMITTED":
            return Admission(GuardResult(code, retry_at=datetime.fromtimestamp(float(detail), UTC)))
        ticket = UsageTicket(request_key, detail, cost_key, unknown_key, reset)
        return Admission(GuardResult("ADMITTED"), ticket)

    def status(self, context: AgentRuntimeContext) -> dict[str, Any]:
        """Return the Plant's current month count for the user-facing near-limit hint."""
        now = self.clock().astimezone(ZoneInfo(context.timezone))
        plant = hashlib.sha256(context.plant_id.encode()).hexdigest()
        period = f"{now.year:04d}-{now.month:02d}"
        key = f"wattweave:usage:{plant}:{period}:count"
        count = int(self.redis.get(key) or 0)
        next_month = (
            now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            + timedelta(days=32)
        ).replace(day=1)
        return {
            "plantId": context.plant_id,
            "timezone": context.timezone,
            "period": period,
            "used": count,
            "limit": self.limits.monthly_requests,
            "nearLimit": (self.limits.monthly_requests * 4 + 4) // 5 <= count
            < self.limits.monthly_requests,
            "resetsAt": next_month.isoformat(),
        }

    def record_title_usage(
        self, context: AgentRuntimeContext, thread_id: str, usage: ModelUsage,
        *, attempt_id: str | None = None,
    ) -> None:
        """Charge a title call once without adding a user request."""
        now = self.clock().astimezone(ZoneInfo(context.timezone))
        plant = hashlib.sha256(context.plant_id.encode()).hexdigest()
        period = f"{now.year:04d}-{now.month:02d}"
        prefix = f"wattweave:usage:{plant}:{period}"
        identity = f"{thread_id}:{attempt_id}" if attempt_id else thread_id
        once_key = f"{prefix}:title:{hashlib.sha256(identity.encode()).hexdigest()}"
        next_month = (
            now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            + timedelta(days=32)
        ).replace(day=1)
        cost = usage.cost_micro_usd(UsageLimits(
            # Standard short-context Luna with a conservative 10% EU
            # regional-processing uplift (OpenAI API pricing, Sep 2026).
            input_per_million_usd=Decimal("0.11"),
            cache_write_per_million_usd=Decimal("0.11"),
            cached_input_per_million_usd=Decimal("0.011"),
            output_per_million_usd=Decimal("0.55"),
        ))
        self.redis.eval("""
            if redis.call('SET', KEYS[1], '1', 'NX', 'EXAT', ARGV[2]) then
                redis.call('INCRBY', KEYS[2], ARGV[1])
                redis.call('EXPIREAT', KEYS[2], ARGV[2])
                return 1
            end
            return 0
        """, 3, once_key, f"{prefix}:cost_micro_usd",
            f"{prefix}:cost_unverified", cost,
            int(next_month.timestamp()) + 86400, int(usage.unpriced_usage))

    def finish(
        self,
        ticket: UsageTicket,
        usage: ModelUsage,
        response: dict[str, Any] | None,
        *,
        success: bool,
    ) -> GuardResult:
        """Settle an admitted turn once; actual model cost is charged even on failure."""
        settled = GuardResult("OK", response) if success else GuardResult("NO_ANSWER")
        payload = json.dumps({
            "code": settled.code, "response": settled.response,
            "usage": {
                "input_tokens": usage.input_tokens,
                "cached_input_tokens": usage.cached_input_tokens,
                "output_tokens": usage.output_tokens,
                "model_calls": usage.model_calls,
                "cost_micro_usd": usage.cost_micro_usd(self.limits),
                "unpriced": usage.unpriced_usage,
                "estimated_input_tokens": usage.estimated_input_tokens,
                "estimated_output_tokens": usage.estimated_output_tokens,
            },
        })
        self.redis.eval(
            _FINISH, 4, ticket.request_key, ticket.cost_key, ticket.count_key,
            ticket.unknown_key, payload, usage.cost_micro_usd(self.limits),
            int(success), ticket.reset_epoch, int(usage.unpriced_usage),
        )
        return settled

    def run(
        self,
        context: AgentRuntimeContext,
        request_id: str,
        invoke: Callable[[ModelUsage], dict[str, Any]],
    ) -> GuardResult:
        """Plain response helper; invoke must attach the supplied callback."""
        admission = self.admit(context, request_id)
        if admission.ticket is None:
            return admission.result

        usage = ModelUsage()
        try:
            response = invoke(usage)
        except Exception:
            self.finish(admission.ticket, usage, None, success=False)
            raise
        return self.finish(admission.ticket, usage, response, success=bool(response.get("message")))
