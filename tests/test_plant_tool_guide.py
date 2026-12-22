"""Catch stale embedded contracts, broken references and invalid guide examples."""
import json
import re
import subprocess
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts/build_plant_tool_guide.py"


def test_offline_guide_embeds_current_contracts_and_valid_examples(tmp_path):
    assert BUILDER.exists(), "The reproducible guide builder is not implemented"
    output = tmp_path / "guide.html"
    # Fixed repository script and pytest-controlled output; no shell/user command.
    subprocess.run(  # noqa: S603
        [sys.executable, str(BUILDER), "--output", str(output)], check=True,
    )
    html = output.read_text()
    payload = re.search(r'<script id="guide-data" type="application/json">(.*?)</script>',
                        html, re.S)
    assert payload
    data = json.loads(payload[1])
    contract = json.loads((ROOT / "shared/home-energy/assets/tool-schemas.json").read_text())
    assert data["documents"]["tool-schemas.json"] == contract
    assert {item["name"] for item in data["tools"]} == {t["name"] for t in contract["tools"]}
    registry = Registry().with_resources(
        (name, Resource.from_contents(doc)) for name, doc in data["documents"].items()
    )
    for tool in data["tools"]:
        assert tool["examples"], tool["name"]
        for example in tool["examples"]:
            pairs = [("request", "model_input_schema"), ("response", "output_schema")]
            for key, schema_key in pairs:
                validator = Draft202012Validator(
                    {"$ref": f"tool-schemas.json#/tools/{tool['index']}/{schema_key}"},
                    registry=registry, format_checker=FormatChecker(),
                )
                validator.validate(example[key])
        # Expansion must preserve the Snapshot external reference's fields.
        if tool["name"] == "get_plant_snapshot":
            assert "components" in tool["schemas"]["output_schema"]["properties"]
            ess = tool["schemas"]["output_schema"]["properties"]["components"]["properties"]["ess"]
            assert "socPercent" in ess["properties"]["properties"]["properties"]
    assert not re.search(r'<(?:script|link)[^>]+(?:src|href)="https?://', html)


def test_committed_guide_is_reproducible():
    assert BUILDER.exists(), "The reproducible guide builder is not implemented"
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(BUILDER), "--check"], capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
