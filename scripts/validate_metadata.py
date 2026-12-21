"""Validate one JSON source, document, or chunk record against its schema."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import jsonschema


ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = {
    "source": ROOT / "data" / "schemas" / "source.schema.json",
    "document": ROOT / "data" / "schemas" / "document.schema.json",
    "chunk": ROOT / "data" / "schemas" / "chunk.schema.json",
}


def validate_metadata(metadata_path: Path, record_type: str) -> list[str]:
    if record_type not in SCHEMAS:
        return [f"unsupported metadata type {record_type!r}"]
    schema_path = SCHEMAS[record_type]
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except OSError as exc:
        return [f"{metadata_path}: cannot read metadata: {exc}"]
    except json.JSONDecodeError as exc:
        return [
            f"{metadata_path}:{exc.lineno}:{exc.colno}: invalid JSON: {exc.msg}"
        ]
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
    except OSError as exc:
        return [f"{schema_path}: cannot read schema: {exc}"]
    except (json.JSONDecodeError, jsonschema.SchemaError) as exc:
        return [f"{schema_path}: invalid JSON Schema: {exc}"]

    validator = jsonschema.Draft202012Validator(
        schema,
        format_checker=jsonschema.FormatChecker(),
    )
    errors = sorted(
        validator.iter_errors(metadata),
        key=lambda item: (list(item.absolute_path), item.message),
    )
    return [
        f"{'.'.join(str(part) for part in error.absolute_path) or '<root>'}: "
        f"{error.message}"
        for error in errors
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--type",
        choices=sorted(SCHEMAS),
        required=True,
        help="Metadata record type",
    )
    parser.add_argument("metadata", type=Path, help="JSON metadata file")
    args = parser.parse_args(argv)
    errors = validate_metadata(args.metadata, args.type)
    if errors:
        print(f"{args.type.title()} metadata validation failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print(f"{args.type.title()} metadata is valid: {args.metadata}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
