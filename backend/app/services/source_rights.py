"""Shared source-catalog loading and usage-rights checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from scripts.validate_source_catalog import validate_catalog


CLEARED_RIGHTS = frozenset(
    {"public_domain_verified", "license_verified", "permission_granted"}
)
SYNTHETIC_TEST_RIGHTS = "synthetic_test_fixture"


class SourceRightsError(ValueError):
    """Raised when source metadata is missing, invalid, or not rights-cleared."""


def load_source_catalog(path: Path) -> dict[str, dict[str, Any]]:
    catalog_path = Path(path)
    errors = validate_catalog(catalog_path)
    if errors:
        raise SourceRightsError("invalid source catalog: " + "; ".join(errors))
    try:
        catalog = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise SourceRightsError(f"cannot read source catalog {catalog_path}: {exc}") from exc
    return {entry["source_id"]: entry for entry in catalog["sources"]}


def require_source_rights(
    source: dict[str, Any],
    *,
    allow_synthetic_test_fixtures: bool = False,
) -> None:
    allowed = set(CLEARED_RIGHTS)
    if allow_synthetic_test_fixtures:
        allowed.add(SYNTHETIC_TEST_RIGHTS)
    if (
        source.get("copyright_status") not in allowed
        or source.get("verification_status") != "rights_verified"
    ):
        raise SourceRightsError(
            "source usage rights must be explicitly verified before processing"
        )
