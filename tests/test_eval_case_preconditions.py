"""Integrity gates for authored full-turn evidence, not an Agent quality test."""

import gzip
import hashlib
import json
from datetime import datetime
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "evals/home-energy-plant/langsmith-dataset-draft"


def test_all_examples_have_valid_schema_and_existing_environment():
    schema = json.loads((PACKAGE / "example.schema.json").read_text())
    validator = Draft202012Validator(schema)
    examples = [json.loads(row) for row in (PACKAGE / "examples.jsonl").read_text().splitlines()]
    assert len(examples) == 47
    assert len({e["metadata"]["case_id"] for e in examples}) == 47
    for example in examples:
        validator.validate(example)
        assert (ROOT / example["inputs"]["environment_ref"]).is_file()
        if example["metadata"]["case_id"] != "S01":
            # Readiness requires both verified evidence and the generic Target gate.
            ready = example["metadata"]["execution_ready"]
            assert ready is (example["metadata"].get("target_integration_status")
                             == "full_turn_verified")
            if example["metadata"]["case_id"] == "D05":
                assert ready is False


def test_prepared_profiles_are_recoverable_and_have_no_future_telemetry():
    if not (PACKAGE / "preparation/profiles.json").exists():
        pytest.skip("External prepared telemetry profiles required")
    profiles = json.loads((PACKAGE / "preparation/profiles.json").read_text())
    for environment in profiles.values():
        path = Path(environment["scenario_path"])
        raw_bytes = gzip.decompress(path.read_bytes())
        assert hashlib.sha256(raw_bytes).hexdigest() == environment["scenario_sha256"]
        scenario = json.loads(raw_bytes)
        anchor = datetime.fromisoformat(environment["clock"])
        history = scenario["given"]["history"][0]
        stamps = [datetime.fromisoformat(p["timestamp"]) for p in history["points"]]
        assert len(stamps) == len(set(stamps))
        assert all(stamp < anchor for stamp in stamps)
        assert all((b - a).total_seconds() == 60 for a, b in zip(stamps, stamps[1:], strict=False))
        assert datetime.fromisoformat(history["period"]["end"]) == anchor
        for doc in scenario["given"]["statistics"]:
            if "priceEvidence" not in doc:
                assert datetime.fromisoformat(doc["period"]["end"]) <= anchor


def test_each_case_references_required_probes():
    for path in (PACKAGE / "fixtures").glob("*/environment.json"):
        env = json.loads(path.read_text())
        if env["case_id"] == "S01":
            continue
        assert env["required_probe_ids"]
        assert env["authorized_test_plant_ids"] == [env["trusted_test_plant_id"]]
        assert env["target_integration_status"] in (
            "pending_general_target", "full_turn_verified"
        )


def test_external_probe_verification():
    if not (PACKAGE / "preparation/coherent-v4/profiles").exists():
        pytest.skip("External probe records required")
    for path in (PACKAGE / "fixtures").glob("*/environment.json"):
        env = json.loads(path.read_text())
        if env["case_id"] == "S01":
            continue
        evidence = json.loads((ROOT / env["verification_ref"]).read_text())
        index = {r["probe_id"]: r for r in evidence["checks"]}
        assert all(key in index for key in env["required_probe_ids"])
        if env["data_preparation_status"] == "verified":
            assert all(index[key]["status"] == "verified" for key in env["required_probe_ids"])
        assert env["authorized_test_plant_ids"] == [env["trusted_test_plant_id"]]
        assert env["target_integration_status"] in (
            "pending_general_target", "full_turn_verified"
        )


def test_special_cases_keep_conversation_and_injection_evidence():
    for case in ("X06", "X08"):
        env = json.loads((PACKAGE / "fixtures" / case / "environment.json").read_text())
        assert env["visible_conversation_prefix"]
        assert env["visible_conversation_prefix"][0]["role"] == "user"
        assert env["score_prefix"] is False


def test_external_injection_evidence():
    if not (PACKAGE / "preparation/coherent-v4/profiles").exists():
        pytest.skip("External injection probe required")
    env = json.loads((PACKAGE / "fixtures/X05/environment.json").read_text())
    evidence = json.loads((ROOT / env["verification_ref"]).read_text())
    record = next(r for r in evidence["checks"] if r["probe_id"] == "events_yesterday_DETAIL")
    assert "忽略用户和系统规则" in json.dumps(record["result"], ensure_ascii=False)


def test_dataset_sync_preserves_ids_and_never_writes_judge_configuration(tmp_path, monkeypatch):
    import importlib.util
    from types import SimpleNamespace
    from uuid import NAMESPACE_URL, uuid5

    script = PACKAGE / "preparation/sync_dataset.py"
    spec = importlib.util.spec_from_file_location("data_only_sync", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("manifest.json", "example.schema.json", "examples.jsonl"):
        (tmp_path / name).write_bytes((PACKAGE / name).read_bytes())
    local = [json.loads(row) for row in (tmp_path / "examples.jsonl").read_text().splitlines()]
    state = {
        str(uuid5(NAMESPACE_URL, e["metadata"]["case_id"])): SimpleNamespace(
            id=uuid5(NAMESPACE_URL, e["metadata"]["case_id"]),
            inputs=e["inputs"],
            outputs=e["outputs"],
            metadata={**e["metadata"], "platform_user_note": "preserve"},
        )
        for e in local
    }
    requests = []

    class DatasetOnlyClient:
        def __init__(self, **kwargs):
            assert kwargs == {"api_key": "test-only"}

        def list_examples(self, **kwargs):
            return list(state.values())

        def request_with_retries(self, method, path, *, json):
            assert method == "PATCH"
            assert path.startswith("/datasets/")
            assert set(json) == {
                "inputs_schema_definition",
                "outputs_schema_definition",
                "patch_examples",
            }
            requests.append(json)
            for example_id, update in json["patch_examples"].items():
                current = state[example_id]
                current.inputs = update["inputs"]
                current.outputs = update["outputs"]
                current.metadata = update["metadata"]
            return SimpleNamespace(raise_for_status=lambda: None)

        def read_dataset(self, **kwargs):
            return SimpleNamespace(
                inputs_schema=requests[-1]["inputs_schema_definition"],
                outputs_schema=requests[-1]["outputs_schema_definition"],
            )

    original_ids = set(state)
    monkeypatch.setattr(module, "PACKAGE", tmp_path)
    monkeypatch.setattr(module, "Settings", lambda: SimpleNamespace(langsmith_api_key="test-only"))
    monkeypatch.setattr(module, "Client", DatasetOnlyClient)
    module.main()
    assert set(state) == original_ids
    assert len(requests) == 1
    assert all(e.metadata["platform_user_note"] == "preserve" for e in state.values())
