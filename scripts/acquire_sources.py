#!/usr/bin/env python3
"""Acquire rights-cleared files listed in the source catalog."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import tempfile
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.services.source_acquisition import (
    DownloadResult,
    SourceAcquisitionError,
    download_source,
)
from scripts.validate_source_catalog import validate_catalog


LOGGER = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--catalog",
        type=Path,
        default=ROOT / "data/sources/source_catalog.yaml",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "data/raw/downloaded_books",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=ROOT / "data/raw/acquisition-report.json",
    )
    parser.add_argument(
        "--source-id",
        action="append",
        help="Limit acquisition to this source ID (repeatable; default: all)",
    )
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--retries", type=int, default=3)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    errors = validate_catalog(args.catalog)
    if errors:
        for error in errors:
            LOGGER.error("%s", error)
        return 2
    try:
        catalog = yaml.safe_load(args.catalog.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        LOGGER.error("Cannot read source catalog (%s)", type(exc).__name__)
        return 2

    sources = catalog["sources"]
    selected_ids = set(args.source_id or ())
    if selected_ids:
        known_ids = {source["source_id"] for source in sources}
        unknown_ids = selected_ids - known_ids
        if unknown_ids:
            parser.error("unknown source IDs: " + ", ".join(sorted(unknown_ids)))
        sources = [source for source in sources if source["source_id"] in selected_ids]

    results: list[DownloadResult] = []
    for source in sources:
        try:
            result = download_source(
                source,
                args.output_dir,
                timeout=args.timeout,
                retries=args.retries,
            )
        except (OSError, SourceAcquisitionError, ValueError) as exc:
            result = DownloadResult(
                source["source_id"],
                "failed",
                message=str(exc),
            )
        results.append(result)
        if result.status == "downloaded":
            LOGGER.info("%s: %s", result.source_id, result.status)
        else:
            LOGGER.warning(
                "%s: %s: %s",
                result.source_id,
                result.status,
                result.message or "no additional details",
            )

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "catalog": str(args.catalog),
        "results": [asdict(result) for result in results],
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=args.report.parent,
            prefix=f".{args.report.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, args.report)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(result.status == "downloaded" for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
