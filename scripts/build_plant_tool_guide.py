"""Build the offline human guide from authoritative contracts and design prose.

Run: .venv/bin/python scripts/build_plant_tool_guide.py [--check]
The generated HTML is a development artifact, never runtime Agent context.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/guides/plant-tools"
OUTPUT = ROOT / "docs/guides/plant-tools.html"
ASSETS = ROOT / "shared/home-energy/assets"


def expand(schema, documents, document="tool-schemas.json", seen=()):
    """Resolve references without dropping siblings or conditional constraints."""
    if isinstance(schema, list):
        return [expand(item, documents, document, seen) for item in schema]
    if not isinstance(schema, dict):
        return schema
    if "$ref" in schema:
        filename, _, pointer = schema["$ref"].partition("#")
        filename = filename or document
        identity = (filename, pointer)
        if identity in seen:
            raise ValueError(f"Recursive schema reference: {identity}")
        target = documents[filename]
        for part in pointer.strip("/").split("/") if pointer else []:
            target = target[part.replace("~1", "/").replace("~0", "~")]
        resolved = expand(target, documents, filename, (*seen, identity))
        siblings = {k: v for k, v in schema.items() if k != "$ref"}
        if siblings:
            return {"allOf": [resolved, expand(siblings, documents, document, seen)]}
        return resolved
    return {key: expand(value, documents, document, seen)
            for key, value in schema.items() if key != "$defs"}


def build():
    files = [ASSETS / "tool-schemas.json", ASSETS / "canonical-plant-schema.json"]
    documents = {path.name: json.loads(path.read_text()) for path in files}
    contract = documents["tool-schemas.json"]
    design_path = ROOT / "docs/design/plant-tool-capability-architecture.md"
    design = design_path.read_text()
    editorial_path = SOURCE / "content.json"
    editorial = json.loads(editorial_path.read_text())
    tools = []
    for index, tool in enumerate(contract["tools"]):
        name = tool["name"]
        match = re.search(rf"### `{name}`[^\n]*\n(.*?)(?=\n### |\n## |\Z)", design, re.S)
        if not match:
            raise ValueError(f"Missing authoritative design section: {name}")
        schema_keys = ("model_input_schema", "input_schema", "output_schema", "error_schema")
        tools.append({**tool, **editorial["tools"][name], "index": index,
                      "design": match[1].strip(),
                      "schemas": {key: expand(tool[key], documents) for key in schema_keys}})
    sources = files + [design_path, editorial_path, SOURCE / "template.html", Path(__file__)]
    payload = {"version": contract["version"], "documents": documents, "tools": tools,
               "glossary": editorial["glossary"],
               "sources": [{"path": str(p.relative_to(ROOT)),
                            "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in sources]}
    # Escape HTML-significant bytes, including future prose containing </script>.
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    encoded = encoded.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (SOURCE / "template.html").read_text().replace("__GUIDE_DATA__", encoded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    html = build()
    if args.check:
        if not args.output.exists() or args.output.read_text() != html:
            print("Guide is stale; run scripts/build_plant_tool_guide.py")
            return 1
        print("Guide matches current sources")
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(html)
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
