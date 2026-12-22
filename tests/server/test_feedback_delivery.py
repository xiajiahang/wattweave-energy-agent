"""Transport contract, including explicit comment removal and one-attempt requests."""
from uuid import uuid4

import pytest
from langsmith import utils

from wattweave_energy_agent.server.feedback_sync import DeliveryError, LangSmithFeedbackDelivery


class Client:
    def __init__(self, failures=()):
        self.calls = []
        self.failures = iter(failures)

    def request_with_retries(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        failure = next(self.failures, None)
        if failure:
            raise failure


def adapter(client):
    delivery = LangSmithFeedbackDelivery.__new__(LangSmithFeedbackDelivery)
    delivery.client = client
    return delivery


def job(**changes):
    return {"feedback_id": str(uuid4()), "trace_id": str(uuid4()), "revision": 1,
            "operation": "upsert", "rating": "up", "comment": None, **changes}


def test_missing_feedback_created_with_stable_id_and_safe_source():
    client = Client([utils.LangSmithNotFoundError("missing")])
    data = job(rating="down", comment="review")
    adapter(client)(data)
    assert [call[0] for call in client.calls] == ["PATCH", "POST"]
    payload = client.calls[-1][2]["request_kwargs"]["json"]
    assert payload["id"] == data["feedback_id"] and payload["run_id"] == data["trace_id"]
    assert payload["key"] == "user_rating" and payload["score"] == 0
    assert payload["comment"] == "review" and payload["value"] == "down"
    assert payload["feedback_source"] == {"type": "api", "metadata": {
        "source": "wattweave_http_user_feedback", "initial_revision": 1,
    }}
    assert all(call[2]["stop_after_attempt"] == 1 for call in client.calls)


def test_update_explicitly_clears_comment():
    client = Client()
    adapter(client)(job())
    assert len(client.calls) == 1
    payload = client.calls[0][2]["request_kwargs"]["json"]
    assert payload == {"score": 1, "value": "up", "comment": None}


def test_create_conflict_updates_same_id_without_duplicate():
    client = Client([utils.LangSmithNotFoundError("missing"),
                     utils.LangSmithConflictError("already exists")])
    data = job()
    adapter(client)(data)
    assert [call[0] for call in client.calls] == ["PATCH", "POST", "PATCH"]
    assert client.calls[0][1] == client.calls[-1][1] == f"/feedback/{data['feedback_id']}"


def test_delete_missing_feedback_is_success():
    client = Client([utils.LangSmithNotFoundError("missing")])
    adapter(client)(job(operation="delete"))
    assert len(client.calls) == 1 and client.calls[0][0] == "DELETE"


@pytest.mark.parametrize(("error", "retryable", "code"), [
    (utils.LangSmithRequestTimeout("private body"), True, "remote_unavailable"),
    (utils.LangSmithRateLimitError("private body"), True, "remote_unavailable"),
    (utils.LangSmithAPIError("private body"), True, "remote_unavailable"),
    (utils.LangSmithAuthError("secret body"), False, "remote_permission"),
    (utils.LangSmithUserError("private body"), False, "remote_rejected"),
])
def test_errors_have_safe_code_and_no_implicit_retry(error, retryable, code):
    client = Client([error])
    with pytest.raises(DeliveryError) as caught:
        adapter(client)(job())
    assert str(caught.value) == code and caught.value.retryable == retryable
    assert len(client.calls) == 1
