"""Approved one-time curation migration; never edits source examples or Judge settings."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from uuid import UUID, uuid5

from langsmith import Client

from wattweave_energy_agent.config import Settings

FOLDER = Path(__file__).resolve().parent
SOURCE_ID = "9c55fcad-6e4c-5382-86c2-196ff2e6f94e"
AGENT_TAG = "3cb8f2f8-b15d-5469-9202-735418bf4c3a"
JUDGE = "e332ba6d-6c43-5bd6-9357-794ccd17bd4e"
NAMESPACE = UUID("11e87ea1-a694-5345-8cef-473b2c847fdf")


def fingerprint(example):
    return hashlib.sha256(
        json.dumps(
            {
                "inputs": example.inputs,
                "outputs": example.outputs,
                "metadata": example.metadata or {},
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def save(data):
    (FOLDER / "registration.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def main(execute=False):
    inventory = json.loads((FOLDER / "inventory-20261016.json").read_text())
    client = Client(api_key=Settings().langsmith_api_key, auto_batch_tracing=False)
    try:
        source = {e.metadata["case_id"]: e for e in client.list_examples(dataset_id=SOURCE_ID)}
        assert len(source) == 47
        for row in inventory["cases"]:
            assert fingerprint(source[row["case_id"]]) == row["source_content_sha256"], (
                "Source changed since review",
                row["case_id"],
            )
        if not execute:
            print("DRY_RUN: 46 regression candidates + 1 improvement; source verified")
            return
        path = FOLDER / "registration.json"
        state = (
            json.loads(path.read_text())
            if path.exists()
            else {
                "source_dataset_id": SOURCE_ID,
                "source_unchanged": False,
                "judge_settings_modified": False,
                "baseline_frozen": False,
                "datasets": {},
            }
        )
        existing = {d.name: d for d in client.list_datasets()}
        for role, count in (("regression", 46), ("improvement", 1)):
            name = f"wattweave-full-turn-{role}"
            owned = state["datasets"].get(role)
            if name in existing:
                assert owned and owned["id"] == str(existing[name].id), (
                    "Refusing to reuse an unregistered dataset",
                    name,
                )
                dataset = existing[name]
            else:
                dataset = client.create_dataset(
                    name,
                    description=(
                        "WATTWEAVE reviewed full-turn regression candidates; first common-version "
                        "baseline pending. 46 cases including X02 pending evaluation acceptance."
                        if role == "regression"
                        else "WATTWEAVE curated capability/problem improvement cases; D05 blocked on "
                        "interval weather attribution. Not a release regression baseline."
                    ),
                    metadata={
                        "agent": "wattweave-energy-agent",
                        "dataset_role": role,
                        "baseline_status": "candidate" if role == "regression" else "research",
                        "source_dataset_id": SOURCE_ID,
                        "curation_version": "1",
                    },
                    tag_value_ids=[AGENT_TAG],
                )
                state["datasets"][role] = {"id": str(dataset.id), "name": name}
                save(state)  # Persist ownership before uploading examples; safe resumability.
            wanted = [
                e
                for case, e in sorted(source.items())
                if (case == "D05") == (role == "improvement")
            ]
            assert len(wanted) == count
            payloads = []
            for example in wanted:
                meta = dict(example.metadata or {})
                meta.pop("dataset_split", None)
                meta.update(
                    source_dataset_id=SOURCE_ID,
                    source_example_id=str(example.id),
                    dataset_role=role,
                    curation_version="1",
                )
                payloads.append(
                    {
                        "id": str(uuid5(NAMESPACE, f"{dataset.id}:{example.id}")),
                        "inputs": example.inputs,
                        "outputs": example.outputs,
                        "metadata": meta,
                        "split": "base",
                    }
                )
            remote = {str(e.id): e for e in client.list_examples(dataset_id=dataset.id)}
            assert set(remote).issubset({p["id"] for p in payloads})
            missing = [p for p in payloads if p["id"] not in remote]
            if missing:
                client.create_examples(dataset_id=dataset.id, examples=missing)
            remote = {str(e.id): e for e in client.list_examples(dataset_id=dataset.id)}
            assert len(remote) == count
            for payload in payloads:
                actual = remote[payload["id"]]
                actual_metadata = dict(actual.metadata or {})
                split = actual_metadata.pop("dataset_split", None)
                assert split == ["base"]
                assert actual.inputs == payload["inputs"] and actual.outputs == payload["outputs"]
                assert actual_metadata == payload["metadata"]
            state["datasets"][role].update(
                examples_verified=count,
                examples={p["metadata"]["case_id"]: p["id"] for p in payloads},
                inputs_outputs_unchanged=True,
            )
            # Reuse the platform-managed evaluator identity. Never update model/prompt settings.
            rules = client.request_with_retries(
                "GET", "/runs/rules", params={"dataset_id": str(dataset.id)}
            ).json()
            matching = [r for r in rules if r.get("evaluator_id") == JUDGE]
            assert len(matching) <= 1
            if role == "regression":
                if not matching:
                    client.request_with_retries(
                        "POST",
                        "/runs/rules",
                        json={
                            "display_name": (
                                "WATTWEAVE Full-turn Regression Judge — approved candidates"
                            ),
                            "dataset_id": str(dataset.id),
                            "evaluator_id": JUDGE,
                            "sampling_rate": 1.0,
                            "is_enabled": True,
                            "filter": "in(reference_example_id,"
                            + json.dumps([p["id"] for p in payloads], separators=(",", ":"))
                            + ")",
                        },
                    )
                matching = [
                    r
                    for r in client.request_with_retries(
                        "GET", "/runs/rules", params={"dataset_id": str(dataset.id)}
                    ).json()
                    if r.get("evaluator_id") == JUDGE
                ]
                assert len(matching) == 1 and matching[0]["is_enabled"]
                state["datasets"][role]["judge_rule_id"] = matching[0]["id"]
                state["datasets"][role]["judge_evaluator_id"] = JUDGE
            else:
                # D05 is not executable. Do not enable a Judge rule against this blocked case.
                assert not matching
                state["datasets"][role]["judge_rule_enabled"] = False
            save(state)
            print(f"VERIFIED {name}: {count} examples", flush=True)
        after = {e.metadata["case_id"]: e for e in client.list_examples(dataset_id=SOURCE_ID)}
        assert all(fingerprint(after[case]) == fingerprint(e) for case, e in source.items())
        state["source_unchanged"] = True
        save(state)
    finally:
        client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    main(parser.parse_args().execute)
