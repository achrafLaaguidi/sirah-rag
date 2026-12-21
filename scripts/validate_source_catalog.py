"""Validate the YAML Seerah source catalog without acquiring source material."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

import jsonschema
import yaml


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = ROOT / "data" / "sources" / "source_catalog.yaml"
DEFAULT_SCHEMA = ROOT / "data" / "schemas" / "source.schema.json"
EXPECTED_SOURCE_TYPES = {
    "classical_seerah",
    "hadith_collections",
    "classical_islamic_history",
    "scholarly_studies",
    "modern_research_educational_references",
}


def _format_path(parts: Any) -> str:
    return ".".join(str(part) for part in parts) or "<root>"


def validate_catalog(
    catalog_path: Path = DEFAULT_CATALOG,
    schema_path: Path = DEFAULT_SCHEMA,
) -> list[str]:
    errors: list[str] = []
    try:
        catalog = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
    except OSError as exc:
        return [f"{catalog_path}: cannot read catalog: {exc}"]
    except yaml.YAMLError as exc:
        return [f"{catalog_path}: invalid YAML: {exc}"]

    try:
        source_schema = json.loads(schema_path.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(source_schema)
    except OSError as exc:
        return [f"{schema_path}: cannot read schema: {exc}"]
    except (json.JSONDecodeError, jsonschema.SchemaError) as exc:
        return [f"{schema_path}: invalid JSON Schema: {exc}"]

    if not isinstance(catalog, dict):
        return [f"{catalog_path}: catalog root must be a mapping"]
    if not isinstance(catalog.get("catalog_version"), int):
        errors.append(f"{catalog_path}: 'catalog_version' must be an integer")
    definitions = catalog.get("source_type_definitions")
    if not isinstance(definitions, dict):
        errors.append(
            f"{catalog_path}: 'source_type_definitions' must be a mapping"
        )
    else:
        missing_types = EXPECTED_SOURCE_TYPES - definitions.keys()
        unknown_types = definitions.keys() - EXPECTED_SOURCE_TYPES
        if missing_types:
            errors.append(
                f"{catalog_path}: missing source type definitions: "
                f"{', '.join(sorted(missing_types))}"
            )
        if unknown_types:
            errors.append(
                f"{catalog_path}: unknown source type definitions: "
                f"{', '.join(sorted(unknown_types))}"
            )
        for source_type, description in definitions.items():
            if not isinstance(description, str) or not description.strip():
                errors.append(
                    f"{catalog_path}: source type {source_type!r} "
                    "must have a non-empty description"
                )
    sources = catalog.get("sources")
    if not isinstance(sources, list):
        errors.append(f"{catalog_path}: 'sources' must be a list")
        return errors
    if not sources:
        errors.append(f"{catalog_path}: 'sources' must contain at least one source")

    seen: dict[str, int] = {}
    validator = jsonschema.Draft202012Validator(
        source_schema,
        format_checker=jsonschema.FormatChecker(),
    )
    for index, source in enumerate(sources):
        location = f"sources[{index}]"
        if not isinstance(source, dict):
            errors.append(f"{location}: source entry must be a mapping")
            continue
        source_id = source.get("source_id")
        if isinstance(source_id, str):
            if source_id in seen:
                errors.append(
                    f"{location}.source_id: duplicate ID {source_id!r}; "
                    f"first used in sources[{seen[source_id]}]"
                )
            else:
                seen[source_id] = index
        for error in sorted(
            validator.iter_errors(source),
            key=lambda item: (list(item.absolute_path), item.message),
        ):
            errors.append(
                f"{location}.{_format_path(error.absolute_path)}: {error.message}"
            )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "catalog",
        nargs="?",
        type=Path,
        default=DEFAULT_CATALOG,
        help=f"YAML catalog to validate (default: {DEFAULT_CATALOG})",
    )
    parser.add_argument(
        "--schema",
        type=Path,
        default=DEFAULT_SCHEMA,
        help=f"Source JSON Schema (default: {DEFAULT_SCHEMA})",
    )
    args = parser.parse_args(argv)
    errors = validate_catalog(args.catalog, args.schema)
    if errors:
        print("Source catalog validation failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print(f"Source catalog is valid: {args.catalog}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
