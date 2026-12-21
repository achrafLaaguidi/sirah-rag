import copy
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from validate_metadata import validate_metadata
from validate_source_catalog import validate_catalog


class SourceCatalogTests(unittest.TestCase):
    def test_committed_catalog_is_valid_yaml_with_unique_ids(self) -> None:
        catalog_path = ROOT / "data/sources/source_catalog.yaml"
        catalog = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
        ids = [source["source_id"] for source in catalog["sources"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(validate_catalog(catalog_path), [])

    def test_duplicate_source_ids_are_rejected(self) -> None:
        catalog_path = ROOT / "data/sources/source_catalog.yaml"
        catalog = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
        catalog["sources"].append(copy.deepcopy(catalog["sources"][0]))
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "duplicate.yaml"
            path.write_text(yaml.safe_dump(catalog, allow_unicode=True), encoding="utf-8")
            errors = validate_catalog(path)
        self.assertTrue(any("duplicate ID" in error for error in errors), errors)

    def test_invalid_yaml_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "invalid.yaml"
            path.write_text("sources: [unterminated\n", encoding="utf-8")
            errors = validate_catalog(path)
        self.assertTrue(any("invalid YAML" in error for error in errors), errors)

    def test_missing_and_invalid_source_fields_are_reported(self) -> None:
        catalog_path = ROOT / "data/sources/source_catalog.yaml"
        catalog = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
        source = catalog["sources"][0]
        del source["author"]
        source["source_type"] = "made_up_category"
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "invalid_metadata.yaml"
            path.write_text(yaml.safe_dump(catalog, allow_unicode=True), encoding="utf-8")
            errors = validate_catalog(path)
        self.assertTrue(any("author" in error for error in errors), errors)
        self.assertTrue(any("source_type" in error for error in errors), errors)

    def test_catalog_cli_returns_nonzero_on_invalid_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "invalid.yaml"
            path.write_text("sources: [", encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts/validate_source_catalog.py"),
                    str(path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid YAML", result.stderr)


class MetadataSchemaTests(unittest.TestCase):
    def source_metadata(self) -> dict[str, object]:
        catalog = yaml.safe_load(
            (ROOT / "data/sources/source_catalog.yaml").read_text(encoding="utf-8")
        )
        return catalog["sources"][0]

    def test_source_document_and_chunk_schema_examples_validate(self) -> None:
        source = self.source_metadata()
        document = {
            "document_id": "test-document",
            "source_id": source["source_id"],
            "document_type": "book",
            "title": source["title_ar"],
            "language": "ar",
            "edition": "unknown",
            "volume": "unknown",
            "page_start": "unknown",
            "page_end": "unknown",
            "chapter_or_section": "unknown",
            "source_url": "unknown",
            "acquired_at": "not_acquired",
            "copyright_status": "not_verified",
            "text_provenance": {
                "origin": "synthetic test fixture",
                "method": "test",
                "recorded_at": "unknown",
            },
            "verification_notes": "Synthetic metadata only.",
        }
        chunk = {
            "chunk_id": "test-chunk",
            "source_id": source["source_id"],
            "document_id": document["document_id"],
            "title": source["title_ar"],
            "edition": "unknown",
            "chunk_index": 0,
            "reliability_status": "not_assessed",
            "source_type": source["source_type"],
            "text": "نص اختباري",
            "book_title": source["title_ar"],
            "author": source["author"],
            "volume": "unknown",
            "page_start": "unknown",
            "page_end": "unknown",
            "chapter_or_section": "unknown",
            "original_arabic_text": "نص اختباري",
            "language": "ar",
            "text_provenance": {
                "origin": "synthetic test fixture",
                "document_location": "test only",
                "method": "test",
            },
            "verification_notes": "Synthetic test fixture; not a source quotation.",
        }
        records = {"source": source, "document": document, "chunk": chunk}
        with tempfile.TemporaryDirectory() as directory:
            for record_type, metadata in records.items():
                with self.subTest(record_type=record_type):
                    path = pathlib.Path(directory) / f"{record_type}.json"
                    path.write_text(json.dumps(metadata), encoding="utf-8")
                    self.assertEqual(validate_metadata(path, record_type), [])

    def test_schema_rejects_missing_fields_and_invalid_formats(self) -> None:
        source = self.source_metadata()
        del source["author"]
        source["source_id"] = "Contains spaces"
        source["source_url"] = "https://"
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "invalid_source.json"
            path.write_text(json.dumps(source), encoding="utf-8")
            errors = validate_metadata(path, "source")
        self.assertTrue(any("author" in error for error in errors), errors)
        self.assertTrue(any("source_id" in error for error in errors), errors)
        self.assertTrue(any("source_url" in error for error in errors), errors)

    def test_json_syntax_errors_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "invalid.json"
            path.write_text('{"source_id":', encoding="utf-8")
            errors = validate_metadata(path, "source")
        self.assertTrue(any("invalid JSON" in error for error in errors), errors)

    def test_metadata_cli_returns_nonzero_on_invalid_record(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "invalid.json"
            path.write_text("{}", encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts/validate_metadata.py"),
                    "--type",
                    "chunk",
                    str(path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("required property", result.stderr)


if __name__ == "__main__":
    unittest.main()
