from __future__ import annotations

import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
import yaml

from scripts.process_authorized_book_text import main as process_cli_main
from backend.app.services.book_text_pipeline import (
    BookTextError,
    full_book_turath_extraction_status,
    generate_pdfs_for_authorized_books,
    generate_searchable_pdf,
    inspect_turath_page,
    process_authorized_page_export,
    validate_processed_book,
)


REAL_HTTPX_CLIENT = httpx.Client
ROOT = Path(__file__).resolve().parents[2]
SOURCE_ID = "ibn_hisham_sirah"
ARABIC_TEXT = "السِّيرَةُ النَّبَوِيَّةُ، نصٌّ قابلٌ للبحث."


def _write_catalog(directory: Path, *, rights_verified: bool) -> Path:
    data = yaml.safe_load(
        (ROOT / "data/sources/source_catalog.yaml").read_text(encoding="utf-8")
    )
    source = next(item for item in data["sources"] if item["source_id"] == SOURCE_ID)
    if rights_verified:
        source["copyright_status"] = "license_verified"
        source["verification_status"] = "rights_verified"
    catalog = directory / "source_catalog.yaml"
    catalog.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return catalog


def _write_pages(path: Path, records: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )


def _page(
    index: int,
    *,
    volume: int = 1,
    printed_page: int | str = "unknown",
    text: str = ARABIC_TEXT,
    status: str = "extracted",
    url: str | None = None,
) -> dict:
    return {
        "source_id": SOURCE_ID,
        "volume": volume,
        "source_page_index": index,
        "printed_page_number": printed_page,
        "page_url": url or f"https://turath.io/book/23833?page={index}",
        "chapter_or_section": "unknown",
        "raw_text": text,
        "extraction_status": status,
        **({"failure_reason": "source page was unavailable"} if status == "failed" else {}),
    }


class LocalPageExportTests(unittest.TestCase):
    def test_rights_gate_runs_before_attempting_to_read_page_export(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=False)
            with self.assertRaisesRegex(BookTextError, "not cleared"):
                process_authorized_page_export(
                    source_id=SOURCE_ID,
                    input_path=path / "does-not-exist.jsonl",
                    output_dir=path / "out",
                    catalog_path=catalog,
                )
            self.assertFalse((path / "out").exists())

    def test_dry_run_orders_pages_and_reports_missing_indexes_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=True)
            source_export = path / "pages.jsonl"
            _write_pages(source_export, [_page(9), _page(7)])
            expected = path / "expected.json"
            expected.write_text(
                json.dumps(
                    {
                        "source_id": SOURCE_ID,
                        "volumes": [{"volume": 1, "page_indexes": [7, 8, 9]}],
                    }
                ),
                encoding="utf-8",
            )
            result = process_authorized_page_export(
                source_id=SOURCE_ID,
                input_path=source_export,
                output_dir=path / "out",
                catalog_path=catalog,
                expected_pages_path=expected,
                dry_run=True,
            )
            self.assertEqual(result["discovered_page_count"], 2)
            self.assertEqual(result["first_page_index"]["source_page_index"], 7)
            self.assertEqual(result["last_page_index"]["source_page_index"], 9)
            self.assertEqual(
                result["missing_pages"],
                [{"volume": 1, "source_page_index": 8}],
            )
            self.assertEqual(result["completion_status"], "incomplete_or_unverified")
            self.assertFalse((path / "out").exists())

    def test_expected_coverage_provenance_chunks_and_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=True)
            source_export = path / "pages.jsonl"
            first = _page(2, volume=2, printed_page="مقدمة / ٤", text=ARABIC_TEXT)
            second = _page(4, volume=1, printed_page=12, text="ثم وقعت الحادثة.")
            _write_pages(source_export, [first, second])
            expected = path / "expected.json"
            expected.write_text(
                json.dumps(
                    {
                        "source_id": SOURCE_ID,
                        "volumes": [
                            {"volume": 2, "page_indexes": [2]},
                            {"volume": 1, "page_indexes": [4]},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            output = path / "out"
            result = process_authorized_page_export(
                source_id=SOURCE_ID,
                input_path=source_export,
                output_dir=output,
                catalog_path=catalog,
                expected_pages_path=expected,
                max_chunk_chars=200,
                overlap_chars=0,
            )
            self.assertEqual(result["completion_status"], "complete")
            self.assertEqual(result["volume_ranges"][0]["volume"], 1)
            self.assertEqual(result["volume_ranges"][1]["volume"], 2)
            self.assertEqual(result["extracted_page_count"], 2)
            self.assertEqual(result["missing_pages"], [])

            page_files = sorted((output / "pages").glob("*.json"))
            self.assertEqual(len(page_files), 2)
            pages = [json.loads(file.read_text(encoding="utf-8")) for file in page_files]
            self.assertTrue(all(page["raw_text"] for page in pages))
            self.assertTrue(all(page["normalized_text"] for page in pages))
            self.assertTrue(
                all(
                    page["document_metadata"]["source_url"] == page["page_url"]
                    for page in pages
                )
            )
            chunk_records = [
                json.loads(line)
                for line in (output / "chunks.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            arabic_chunk = next(
                item for item in chunk_records if item["text"].startswith("السِّيرَةُ")
            )
            self.assertEqual(
                arabic_chunk["text_provenance"]["origin"],
                "https://turath.io/book/23833?page=2",
            )
            self.assertIn("source page index 2", arabic_chunk["text_provenance"]["document_location"])
            self.assertEqual(arabic_chunk["page_start"], "unknown")

            validated = validate_processed_book(
                source_id=SOURCE_ID,
                output_dir=output,
                catalog_path=catalog,
            )
            self.assertEqual(validated["validated_page_count"], 2)
            resumed = process_authorized_page_export(
                source_id=SOURCE_ID,
                input_path=source_export,
                output_dir=output,
                catalog_path=catalog,
                expected_pages_path=expected,
                max_chunk_chars=200,
                overlap_chars=0,
            )
            self.assertEqual(resumed["completion_status"], "complete")
            self.assertEqual(len(list((output / "pages").glob("*.json"))), 2)
            self.assertTrue((output / "checkpoint.json").is_file())

    def test_duplicate_page_indexes_and_repeated_content_are_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=True)
            source_export = path / "pages.jsonl"
            _write_pages(source_export, [_page(3), _page(3), _page(4)])
            result = process_authorized_page_export(
                source_id=SOURCE_ID,
                input_path=source_export,
                output_dir=path / "out",
                catalog_path=catalog,
                dry_run=True,
            )
            self.assertEqual(
                result["duplicate_page_indexes"],
                [{"volume": 1, "source_page_index": 3}],
            )
            self.assertEqual(len(result["duplicate_page_urls"]), 1)
            self.assertEqual(len(result["duplicate_page_content_hashes"]), 1)
            self.assertEqual(result["completion_status"], "incomplete_or_unverified")

    def test_explicit_failed_page_is_preserved_in_manifest_and_blocks_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=True)
            source_export = path / "pages.jsonl"
            _write_pages(
                source_export,
                [
                    _page(1),
                    {
                        **_page(2, text="", status="failed"),
                        "failure_reason": "HTTP 503 from the authorized source",
                    },
                ],
            )
            expected = path / "expected.json"
            expected.write_text(
                json.dumps(
                    {"source_id": SOURCE_ID, "volumes": [{"volume": 1, "page_indexes": [1, 2]}]}
                ),
                encoding="utf-8",
            )
            result = process_authorized_page_export(
                source_id=SOURCE_ID,
                input_path=source_export,
                output_dir=path / "out",
                catalog_path=catalog,
                expected_pages_path=expected,
            )
            self.assertEqual(result["failed_page_count"], 1)
            self.assertEqual(result["completion_status"], "incomplete_or_unverified")
            page_files = list((path / "out" / "pages").glob("*.json"))
            self.assertEqual(len(page_files), 2)

    def test_invalid_export_fields_and_malformed_json_fail_explicitly(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=True)
            bad_url = path / "bad-url.jsonl"
            _write_pages(bad_url, [_page(1, url="file:///tmp/book.txt")])
            with self.assertRaisesRegex(BookTextError, "absolute HTTP or HTTPS"):
                process_authorized_page_export(
                    source_id=SOURCE_ID,
                    input_path=bad_url,
                    output_dir=path / "out",
                    catalog_path=catalog,
                    dry_run=True,
                )
            malformed = path / "bad-json.jsonl"
            malformed.write_text("{broken\n", encoding="utf-8")
            with self.assertRaisesRegex(BookTextError, "invalid JSON"):
                process_authorized_page_export(
                    source_id=SOURCE_ID,
                    input_path=malformed,
                    output_dir=path / "out",
                    catalog_path=catalog,
                    dry_run=True,
                )

    def test_changed_page_output_requires_explicit_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=True)
            source_export = path / "pages.jsonl"
            _write_pages(source_export, [_page(1)])
            output = path / "out"
            process_authorized_page_export(
                source_id=SOURCE_ID,
                input_path=source_export,
                output_dir=output,
                catalog_path=catalog,
            )
            _write_pages(source_export, [_page(1, text="محتوى مختلف.")])
            with self.assertRaisesRegex(BookTextError, "refusing to overwrite changed page"):
                process_authorized_page_export(
                    source_id=SOURCE_ID,
                    input_path=source_export,
                    output_dir=output,
                    catalog_path=catalog,
                )

    def test_existing_output_directory_cannot_be_reused_for_another_source(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=True)
            source_export = path / "pages.jsonl"
            _write_pages(source_export, [_page(1)])
            output = path / "out"
            process_authorized_page_export(
                source_id=SOURCE_ID,
                input_path=source_export,
                output_dir=output,
                catalog_path=catalog,
            )
            manifest_path = output / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["source_id"] = "another_source"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(BookTextError, "belongs to another source"):
                process_authorized_page_export(
                    source_id=SOURCE_ID,
                    input_path=source_export,
                    output_dir=output,
                    catalog_path=catalog,
                )

    def test_manifest_paths_cannot_escape_pages_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=True)
            source_export = path / "pages.jsonl"
            _write_pages(source_export, [_page(1)])
            output = path / "out"
            process_authorized_page_export(
                source_id=SOURCE_ID,
                input_path=source_export,
                output_dir=output,
                catalog_path=catalog,
            )
            manifest_path = output / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["pages"][0]["page_file"] = "../../README.md"
            manifest_path.write_text(
                json.dumps(manifest, ensure_ascii=False),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(BookTextError, "unsafe page filename"):
                validate_processed_book(
                    source_id=SOURCE_ID,
                    output_dir=output,
                    catalog_path=catalog,
                )


class TurathInspectionTests(unittest.TestCase):
    def test_single_page_inspection_uses_verified_public_html_structure(self):
        html = """
        <!doctype html><html lang="ar" dir="rtl"><head>
        <title>سيرة ابن هشام - الصفحة ٣</title>
        <link rel="prev" href="/book/23833?page=2">
        <link rel="next" href="/book/23833?page=4">
        </head><body><main><div class="reader"><div class="reader-body">
        <div class="reader-main"><h1 class="sr-only">عنوان</h1>
        <article class="paper"><p>نص لا ينبغي إرجاعه من inspector.</p></article>
        <div class="page-no">مقدمة / ٤</div><nav class="pager"></nav>
        </div></div></div></main></body></html>
        """
        request_urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            request_urls.append(str(request.url))
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                text=html,
                request=request,
            )

        with tempfile.TemporaryDirectory() as directory:
            catalog = _write_catalog(Path(directory), rights_verified=False)
            with patch(
                "backend.app.services.book_text_pipeline.httpx.Client",
                side_effect=lambda **kwargs: REAL_HTTPX_CLIENT(
                    transport=httpx.MockTransport(handler),
                    **kwargs,
                ),
            ):
                result = inspect_turath_page(
                    source_id=SOURCE_ID,
                    page_index=3,
                    catalog_path=catalog,
                )
        self.assertEqual(len(request_urls), 1)
        self.assertEqual(request_urls[0], "https://turath.io/book/23833?page=3")
        self.assertEqual(result["main_content_selector"], "article.paper")
        self.assertEqual(result["printed_page_label"], "مقدمة / ٤")
        self.assertEqual(
            result["navigation"]["next"],
            "https://turath.io/book/23833?page=4",
        )
        self.assertFalse(result["full_book_extraction_enabled"])
        self.assertNotIn("نص لا ينبغي", json.dumps(result, ensure_ascii=False))

    def test_unexpected_structure_and_http_restrictions_fail(self):
        def response_for(body: str, status: int = 200):
            def handler(request: httpx.Request) -> httpx.Response:
                return httpx.Response(
                    status,
                    headers={"content-type": "text/html"},
                    text=body,
                    request=request,
                )

            return handler

        with tempfile.TemporaryDirectory() as directory:
            catalog = _write_catalog(Path(directory), rights_verified=False)
            with patch(
                "backend.app.services.book_text_pipeline.httpx.Client",
                side_effect=lambda **kwargs: REAL_HTTPX_CLIENT(
                    transport=httpx.MockTransport(response_for("<html><title>x</title></html>")),
                    **kwargs,
                ),
            ):
                with self.assertRaisesRegex(BookTextError, "unexpected or incomplete"):
                    inspect_turath_page(
                        source_id=SOURCE_ID,
                        page_index=3,
                        catalog_path=catalog,
                    )
            with patch(
                "backend.app.services.book_text_pipeline.httpx.Client",
                side_effect=lambda **kwargs: REAL_HTTPX_CLIENT(
                    transport=httpx.MockTransport(response_for("blocked", status=403)),
                    **kwargs,
                ),
            ):
                with self.assertRaises(BookTextError):
                    inspect_turath_page(
                        source_id=SOURCE_ID,
                        page_index=3,
                        catalog_path=catalog,
                    )


class SearchablePdfTests(unittest.TestCase):
    def _font_path(self) -> Path | None:
        candidates = [
            Path("/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
        ]
        return next((font for font in candidates if font.is_file()), None)

    def test_pdf_embeds_font_and_keeps_arabic_searchable(self):
        font = self._font_path()
        if font is None:
            self.skipTest("No locally installed Arabic-capable test font")
        from pypdf import PdfReader

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=True)
            source_export = path / "pages.jsonl"
            _write_pages(
                source_export,
                [
                    _page(3, printed_page="مقدمة / ٤", text=ARABIC_TEXT),
                    _page(4, printed_page=5, text=("حدث تاريخي. " + ARABIC_TEXT) * 160),
                ],
            )
            expected = path / "expected.json"
            expected.write_text(
                json.dumps(
                    {"source_id": SOURCE_ID, "volumes": [{"volume": 1, "page_indexes": [3, 4]}]}
                ),
                encoding="utf-8",
            )
            output = path / "out"
            process_authorized_page_export(
                source_id=SOURCE_ID,
                input_path=source_export,
                output_dir=output,
                catalog_path=catalog,
                expected_pages_path=expected,
            )
            pdf_path = generate_searchable_pdf(
                source_id=SOURCE_ID,
                output_dir=output,
                font_path=font,
                catalog_path=catalog,
            )
            reader = PdfReader(str(pdf_path))
            extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
            self.assertGreaterEqual(len(reader.pages), 2)
            self.assertIn("السِّيرَةُ", extracted)
            self.assertIn("النَّبَوِيَّةُ", extracted)
            self.assertIn("الصفحة المطبوعة", extracted)
            self.assertLess(
                extracted.index("السِّيرَةُ"),
                extracted.index("النَّبَوِيَّةُ"),
            )
            fonts = [
                resource.get_object()
                for page in reader.pages
                for resource in page["/Resources"]["/Font"].get_object().values()
            ]
            font_descriptors = []
            for font_object in fonts:
                font = font_object.get_object()
                descendants = font.get("/DescendantFonts")
                font_dictionaries = (
                    [item.get_object() for item in descendants]
                    if descendants
                    else [font]
                )
                font_descriptors.extend(
                    dictionary.get("/FontDescriptor")
                    for dictionary in font_dictionaries
                    if dictionary.get("/FontDescriptor")
                )
            self.assertTrue(
                any(
                    any(key in descriptor.get_object() for key in ("/FontFile2", "/FontFile3"))
                    for descriptor in font_descriptors
                )
            )
            self.assertEqual(
                json.loads((output / "manifest.json").read_text(encoding="utf-8"))[
                    "pdf_generation_status"
                ],
                "generated",
            )

    def test_pdf_requires_verified_source_and_font(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=False)
            with self.assertRaisesRegex(BookTextError, "not cleared"):
                generate_searchable_pdf(
                    source_id=SOURCE_ID,
                    output_dir=path / "missing",
                    font_path=path / "font.ttf",
                    catalog_path=catalog,
                )

    def test_full_book_turath_extraction_stays_disabled(self):
        self.assertEqual(
            full_book_turath_extraction_status(),
            "disabled_terms_and_edition_rights_not_verified",
        )

    def test_pdf_all_reports_unverified_sources_without_reading_book_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=False)
            result = generate_pdfs_for_authorized_books(
                output_root=path / "missing-output",
                font_path=path / "missing-font.ttf",
                catalog_path=catalog,
            )
        self.assertEqual(result["status"], "partial_or_blocked")
        self.assertEqual(len(result["results"]), 8)
        self.assertTrue(all(item["status"] == "blocked" for item in result["results"]))

    def test_pdf_all_cli_reports_source_statuses(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            catalog = _write_catalog(path, rights_verified=False)
            output = StringIO()
            with redirect_stdout(output):
                exit_code = process_cli_main(
                    [
                        "pdf-all",
                        "--output-root",
                        str(path / "missing-output"),
                        "--font",
                        str(path / "missing-font.ttf"),
                        "--catalog",
                        str(catalog),
                    ]
                )
        self.assertEqual(exit_code, 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["status"], "partial_or_blocked")
        self.assertEqual(len(result["results"]), 8)
        self.assertTrue(all(item["status"] == "blocked" for item in result["results"]))
