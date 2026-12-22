"""Thread derivation (plant/user prefix + session nonce), ownership, registry."""

import re

import pytest
from fastapi import HTTPException

from wattweave_energy_agent.server.threads import (
    ThreadRegistry,
    assert_thread_ownership,
    derive_thread_id,
    parse_thread_id,
    thread_belongs_to,
)


def test_derive_thread_id_shape() -> None:
    thread_id = derive_thread_id("u1", "plant_demo")
    assert re.fullmatch(r"plant:plant_demo:user:u1:s:[A-Za-z0-9_-]+", thread_id)


def test_derive_thread_id_unique_nonces() -> None:
    assert derive_thread_id("u1", "p") != derive_thread_id("u1", "p")


def test_thread_belongs_to_positive_and_negative() -> None:
    thread_id = derive_thread_id("u1", "plant_demo")
    assert thread_belongs_to(thread_id, "u1", "plant_demo")
    assert not thread_belongs_to(thread_id, "u2", "plant_demo")
    assert not thread_belongs_to(thread_id, "u1", "plant_other")
    # prefix forgery: an empty nonce must not pass
    assert not thread_belongs_to("plant:plant_demo:user:u1:s:", "u1", "plant_demo")


def test_assert_thread_ownership_raises_404() -> None:
    with pytest.raises(HTTPException) as excinfo:
        assert_thread_ownership("plant:p:user:other:s:x", "u1", "p")
    assert excinfo.value.status_code == 404


def test_parse_thread_id() -> None:
    thread_id = derive_thread_id("u1", "plant_demo")
    parsed = parse_thread_id(thread_id)
    assert parsed == {"plant_id": "plant_demo", "user_id": "u1"}
    assert parse_thread_id("garbage") is None


def test_registry_register_and_list() -> None:
    registry = ThreadRegistry()
    registry.register("u1", "plant_demo", "t-a")
    registry.register("u1", "plant_demo", "t-b")
    registry.register("u2", "plant_demo", "t-c")
    mine = registry.list_for("u1")
    assert [r.thread_id for r in mine] == ["t-b", "t-a"]  # newest first
    assert mine[0].plant_id == "plant_demo"
