#!/usr/bin/env python3
"""Inspect one Turath page or process a rights-cleared local page-text export."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.services.book_text_pipeline import (
    BookTextError,
    full_book_turath_extraction_status,
    generate_pdfs_for_authorized_books,
    generate_searchable_pdf,
    inspect_turath_page,
    process_authorized_page_export,
    validate_processed_book,
)


def _common_source_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--source-id", required=True, help="Existing catalog source ID")
    parser.add_argument(
        "--catalog",
        type=Path,
        default=Path("data/sources/source_catalog.yaml"),
        help="Path to the source catalog",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Rights-gated local book text processing. Turath inspection is "
            "single-page only; full-book extraction is disabled pending rights review."
        )
    )
    commands = parser.add_subparsers(dest="command", required=True)

    inspect = commands.add_parser(
        "inspect-turath",
        help="Inspect one ordinary Turath HTML page without extracting its text",
    )
    _common_source_options(inspect)
    inspect.add_argument(
        "--page-index",
        type=int,
        required=True,
        help="Turath URL page query value; not the printed book page number",
    )

    process = commands.add_parser(
        "process",
        help="Process an authorized local UTF-8 JSONL page export",
    )
    _common_source_options(process)
    process.add_argument("--input", type=Path, required=True, help="Input page JSONL")
    process.add_argument("--output-dir", type=Path, required=True, help="Generated output folder")
    process.add_argument(
        "--expected-pages",
        type=Path,
        help="User-verified JSON list of expected source page indexes by volume",
    )
    process.add_argument(
        "--dry-run",
        action="store_true",
        help="Report ordering, missing pages, duplicates, and coverage without writing",
    )
    process.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow replacing generated page/text outputs whose content changed",
    )
    process.add_argument("--max-chunk-chars", type=int, default=1800)
    process.add_argument("--overlap-chars", type=int, default=200)

    validate = commands.add_parser("validate", help="Validate generated page records and provenance")
    _common_source_options(validate)
    validate.add_argument("--output-dir", type=Path, required=True)

    pdf = commands.add_parser("pdf", help="Generate a searchable PDF from local extracted text")
    _common_source_options(pdf)
    pdf.add_argument("--output-dir", type=Path, required=True)
    pdf.add_argument(
        "--font",
        type=Path,
        required=True,
        help="Path to a licensed Arabic TrueType/OpenType font, e.g. Noto Naskh Arabic",
    )
    pdf.add_argument("--overwrite", action="store_true")

    pdf_all = commands.add_parser(
        "pdf-all",
        help="Generate PDFs for every rights-cleared book with a local extraction",
    )
    pdf_all.add_argument("--output-root", type=Path, required=True)
    pdf_all.add_argument(
        "--font",
        type=Path,
        required=True,
        help="Path to a licensed Arabic TrueType/OpenType font",
    )
    pdf_all.add_argument(
        "--catalog",
        type=Path,
        default=Path("data/sources/source_catalog.yaml"),
    )
    pdf_all.add_argument("--overwrite", action="store_true")

    commands.add_parser(
        "turath-status",
        help="Show whether full-book Turath extraction is enabled",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "inspect-turath":
            result = inspect_turath_page(
                source_id=args.source_id,
                page_index=args.page_index,
                catalog_path=args.catalog,
            )
        elif args.command == "process":
            result = process_authorized_page_export(
                source_id=args.source_id,
                input_path=args.input,
                output_dir=args.output_dir,
                catalog_path=args.catalog,
                expected_pages_path=args.expected_pages,
                dry_run=args.dry_run,
                overwrite=args.overwrite,
                max_chunk_chars=args.max_chunk_chars,
                overlap_chars=args.overlap_chars,
            )
        elif args.command == "validate":
            result = validate_processed_book(
                source_id=args.source_id,
                output_dir=args.output_dir,
                catalog_path=args.catalog,
            )
        elif args.command == "pdf":
            path = generate_searchable_pdf(
                source_id=args.source_id,
                output_dir=args.output_dir,
                font_path=args.font,
                catalog_path=args.catalog,
                overwrite=args.overwrite,
            )
            result = {"source_id": args.source_id, "pdf_file": str(path)}
        elif args.command == "pdf-all":
            result = generate_pdfs_for_authorized_books(
                output_root=args.output_root,
                font_path=args.font,
                catalog_path=args.catalog,
                overwrite=args.overwrite,
            )
        else:
            result = {
                "full_book_turath_extraction": full_book_turath_extraction_status(),
                "reason": (
                    "No published terms or edition-specific permission for "
                    "automated full-text retrieval and local reproduction were verified."
                ),
            }
    except BookTextError as exc:
        print(f"book-text processing failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
