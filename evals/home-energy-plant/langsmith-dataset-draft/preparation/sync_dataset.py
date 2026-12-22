"""Update only Dataset schemas/Examples; preserve Agent tags and Judge configuration."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from jsonschema import Draft202012Validator
from langsmith import Client

from wattweave_energy_agent.config import Settings

PACKAGE = Path(__file__).resolve().parents[1]


def main():
    manifest_path = PACKAGE / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    schema = json.loads((PACKAGE / "example.schema.json").read_text())
    examples = [json.loads(row) for row in (PACKAGE / "examples.jsonl").read_text().splitlines()]
    validator = Draft202012Validator(schema)
    for example in examples:
        validator.validate(example)
    client = Client(api_key=Settings().langsmith_api_key)
    dataset_id = manifest["remote_dataset_id"]
    remote = {e.metadata["case_id"]: e for e in client.list_examples(dataset_id=dataset_id)}
    assert set(remote) == {e["metadata"]["case_id"] for e in examples}
    updates = []
    for example in examples:
        original = remote[example["metadata"]["case_id"]]
        # Do not overwrite business edits made in the platform during data preparation.
        assert all(original.inputs[k] == example["inputs"][k] for k in ("question", "context"))
        assert all(
            original.outputs.get(k) == value
            for k, value in example["outputs"].items()
            if k != "reference_facts"
        ), example["metadata"]["case_id"]
        updates.append(
            {
                "id": str(original.id),
                "inputs": example["inputs"],
                "outputs": example["outputs"],
                "metadata": {**original.metadata, **example["metadata"]},
            }
        )
    # Atomic Dataset update avoids a window where old Examples violate the new schema.
    response = client.request_with_retries(
        "PATCH",
        "/datasets/" + dataset_id,
        json={
            "inputs_schema_definition": schema["properties"]["inputs"],
            "outputs_schema_definition": schema["properties"]["outputs"],
            "patch_examples": {u["id"]: {k: v for k, v in u.items() if k != "id"} for u in updates},
        },
    )
    response.raise_for_status()
    verified = 0
    for remote_example in client.list_examples(dataset_id=dataset_id):
        case = remote_example.metadata["case_id"]
        local = next(e for e in examples if e["metadata"]["case_id"] == case)
        assert remote_example.id == remote[case].id
        assert remote_example.inputs == local["inputs"], case
        assert remote_example.outputs == local["outputs"], case
        assert all(remote_example.metadata[k] == v for k, v in local["metadata"].items()), case
        verified += 1
    assert verified == 47
    dataset = client.read_dataset(dataset_id=dataset_id)
    assert dataset.inputs_schema == schema["properties"]["inputs"]
    assert dataset.outputs_schema == schema["properties"]["outputs"]
    manifest.update(
        schema_version="draft-6",
        source_sha256=examples[0]["metadata"]["source_sha256"],
        status="uploaded_and_readback_verified",
        verified_at=datetime.now(UTC).isoformat(),
        verified_example_count=verified,
        prepared_case_count=46,
        data_verified_cases=[
            e["metadata"]["case_id"]
            for e in examples
            if e["metadata"].get("data_preparation_status") == "verified"
        ],
        data_resolution_needed_cases=[
            e["metadata"]["case_id"]
            for e in examples
            if e["metadata"].get("data_preparation_status") == "needs_resolution"
        ],
        preparation_index="preparation/case-preparation-index.json",
        judge_configuration_modified=False,
    )
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "dataset_id": dataset_id,
                "verified_examples": verified,
                "example_ids_preserved": True,
                "judge_configuration_modified": False,
            }
        )
    )


if __name__ == "__main__":
    main()
