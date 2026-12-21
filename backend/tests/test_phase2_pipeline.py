import json
import math
import pathlib
import tempfile
import unittest
import unicodedata
import yaml
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[2]
import sys

sys.path.insert(0, str(ROOT))

from backend.app.rag.vector_store import QdrantVectorStore
from backend.app.services.document_ingestion import (
    DocumentExtractionError,
    extract_document,
)
from backend.app.services.embedding_service import (
    BGE_M3_DIMENSIONS,
    BgeM3EmbeddingService,
    validate_embeddings,
)
from backend.app.services.ingestion_pipeline import IngestionPipeline
from backend.app.core.settings import IngestionSettings
from backend.app.services.semantic_chunking import TextSegment, chunk_segments
from backend.app.services.text_cleaning import clean_text


def _write_simple_pdf(path: pathlib.Path, page_texts: list[str]) -> None:
    page_ids = [3 + index * 2 for index in range(len(page_texts))]
    font_id = 3 + len(page_texts) * 2
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        (
            f"<< /Type /Pages /Kids [{' '.join(f'{page_id} 0 R' for page_id in page_ids)}] "
            f"/Count {len(page_texts)} >>"
        ).encode(),
    ]
    for index, text in enumerate(page_texts):
        page_id = page_ids[index]
        content_id = page_id + 1
        escaped_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped_text}) Tj ET".encode("ascii")
        objects.extend(
            [
                (
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 {font_id} 0 R >> >> "
                    f"/Contents {content_id} 0 R >>"
                ).encode(),
                f"<< /Length {len(stream)} >>\nstream\n".encode()
                + stream
                + b"\nendstream",
            ]
        )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    content = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for object_id, body in enumerate(objects, start=1):
        offsets.append(len(content))
        content.extend(f"{object_id} 0 obj\n".encode() + body + b"\nendobj\n")
    xref_offset = len(content)
    content.extend(f"xref\n0 {len(offsets)}\n".encode())
    content.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        content.extend(f"{offset:010d} 00000 n \n".encode())
    content.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode()
    )
    path.write_bytes(content)


def _chunk(
    source_id: str = "source-a",
    document_id: str = "document-a",
    text: str = "A synthetic historical passage.",
):
    return chunk_segments(
        [TextSegment(text, page_number=1, chapter_or_section="Test section")],
        source_id=source_id,
        document_id=document_id,
        title="Synthetic Seerah document",
        author="Synthetic author",
        edition="synthetic edition",
        volume=1,
        language="en",
        source_type="classical_seerah",
        text_provenance={"origin": "synthetic fixture", "method": "test"},
        verification_notes="Synthetic fixture; no historical source text.",
        max_chars=500,
        overlap_chars=0,
    )[0]


class ExtractionAndCleaningTests(unittest.TestCase):
    def test_txt_preserves_arabic_unicode_and_unknown_page_location(self):
        text = "إِنَّ السِّيرَةَ النَّبَوِيَّةَ، نصٌّ تجريبي."
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "arabic.txt"
            path.write_text(text, encoding="utf-8")
            document = extract_document(path)
        self.assertEqual(document.pages[0].text, text)
        self.assertIsNone(document.pages[0].page_number)

    def test_pdf_extracts_selectable_text_and_page_number(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "synthetic.pdf"
            _write_simple_pdf(path, ["A synthetic event.", "A second page."])
            document = extract_document(path)
        self.assertEqual(document.format, "pdf")
        self.assertEqual([page.page_number for page in document.pages], [1, 2])
        self.assertIn("A synthetic event.", document.pages[0].text)
        self.assertIn("A second page.", document.pages[1].text)

    def test_unsupported_and_scanned_documents_fail_explicitly(self):
        with tempfile.TemporaryDirectory() as directory:
            unsupported = pathlib.Path(directory) / "document.docx"
            unsupported.write_text("not parsed", encoding="utf-8")
            with self.assertRaisesRegex(DocumentExtractionError, "unsupported"):
                extract_document(unsupported)

            scanned = pathlib.Path(directory) / "scanned.pdf"
            _write_simple_pdf(scanned, [""])
            with self.assertRaisesRegex(DocumentExtractionError, "OCR is not implemented"):
                extract_document(scanned)

            mixed = pathlib.Path(directory) / "mixed.pdf"
            _write_simple_pdf(mixed, ["Selectable page.", ""])
            with self.assertRaisesRegex(DocumentExtractionError, "refusing to silently omit"):
                extract_document(mixed)

    def test_cleaning_preserves_diacritics_and_punctuation(self):
        text = "ا\u0654ِنَّ\u00a0الرَّسُولَ؟\x00\n\n\nوالسيرة؛"
        cleaned = clean_text(text + "\u200f")
        expected = unicodedata.normalize("NFC", "ا\u0654ِنَّ الرَّسُولَ؟")
        self.assertEqual(cleaned, f"{expected}\n\nوالسيرة؛\u200f")


class ChunkingTests(unittest.TestCase):
    def _chunks(self, segments, **overrides):
        options = {
            "source_id": "source-a",
            "document_id": "document-a",
            "title": "Synthetic book",
            "author": "Synthetic author",
            "edition": "synthetic edition",
            "volume": 1,
            "language": "ar",
            "source_type": "classical_seerah",
            "text_provenance": {"origin": "synthetic", "method": "test"},
            "verification_notes": "Synthetic fixture only.",
            "max_chars": 38,
            "overlap_chars": 8,
        }
        options.update(overrides)
        return chunk_segments(segments, **options)

    def test_order_chapter_boundaries_pages_and_stable_unique_ids(self):
        segments = [
            TextSegment("حدث أول. ثم حدث ثان.", 1, "الفصل الأول"),
            TextSegment("حدث ثالث. حدث رابع.", 2, "الفصل الثاني"),
        ]
        first = self._chunks(segments)
        second = self._chunks(segments)
        self.assertEqual([chunk.chunk_id for chunk in first], [chunk.chunk_id for chunk in second])
        self.assertEqual(len(first), len({chunk.chunk_id for chunk in first}))
        self.assertEqual([chunk.chunk_index for chunk in first], list(range(len(first))))
        self.assertEqual(first[0].chapter_or_section, "الفصل الأول")
        self.assertEqual(first[-1].chapter_or_section, "الفصل الثاني")
        self.assertEqual(first[0].page_start, 1)
        self.assertTrue(all(chunk.reliability_status == "not_assessed" for chunk in first))
        self.assertTrue(all(len(chunk.text) <= 38 for chunk in first))

    def test_long_sentences_are_bounded_and_input_errors_are_rejected(self):
        text = "كلمة " * 40
        chunks = self._chunks([TextSegment(text, 3, "unknown")])
        self.assertTrue(all(len(chunk.text) <= 38 for chunk in chunks))
        long_word = "م" * 90
        split_word_chunks = self._chunks(
            [TextSegment(long_word, 3, "unknown")],
            max_chars=38,
            overlap_chars=0,
        )
        self.assertEqual("".join(chunk.text for chunk in split_word_chunks), long_word)
        repeated = self._chunks(
            [TextSegment("aa bb aa bb", 3, "unknown")],
            max_chars=5,
            overlap_chars=0,
        )
        self.assertEqual([chunk.text for chunk in repeated], ["aa bb", "aa bb"])
        self.assertNotEqual(repeated[0].chunk_id, repeated[1].chunk_id)
        with self.assertRaisesRegex(ValueError, "smaller than"):
            self._chunks([TextSegment("text")], overlap_chars=38)

    def test_overlap_repeats_a_bounded_tail_without_crossing_chapters(self):
        chunks = self._chunks(
            [TextSegment("one. two. three. four. five.", 1, "chapter-a")],
            max_chars=20,
            overlap_chars=10,
        )
        self.assertGreaterEqual(len(chunks), 2)
        self.assertIn("three.", chunks[0].text)
        self.assertIn("three.", chunks[1].text)
        self.assertTrue(all(len(chunk.text) <= 20 for chunk in chunks))


class EmbeddingTests(unittest.TestCase):
    class Tokenizer:
        def encode(self, text, add_special_tokens=False):
            return list(range(len(text)))

        def decode(self, tokens, skip_special_tokens=True):
            return "x" * len(tokens)

    class Model:
        def __init__(self):
            self.tokenizer = EmbeddingTests.Tokenizer()
            self.calls = []

        def encode(self, texts, **kwargs):
            self.calls.append((texts, kwargs))
            return {
                "dense_vecs": [
                    [1.0] + [0.0] * (BGE_M3_DIMENSIONS - 1) for _ in texts
                ]
            }

    def test_lazy_model_use_batching_long_input_and_normalized_vectors(self):
        self.assertIsNone(BgeM3EmbeddingService()._model)
        model = self.Model()
        service = BgeM3EmbeddingService(
            model=model,
            batch_size=2,
            max_tokens=5,
        )
        self.assertIs(service._model, model)
        vectors = service.embed(["short", "a" * 11])
        self.assertEqual(len(vectors), 2)
        self.assertGreater(len(model.calls[0][0]), 2)
        self.assertTrue(all(len(vector) == BGE_M3_DIMENSIONS for vector in vectors))
        self.assertAlmostEqual(math.sqrt(sum(value * value for value in vectors[0])), 1.0)
        self.assertEqual(validate_embeddings(vectors, expected_count=2), BGE_M3_DIMENSIONS)

    def test_invalid_embedding_values_and_dimensions_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "count mismatch"):
            validate_embeddings([[1.0]], expected_count=2)
        with self.assertRaisesRegex(ValueError, "non-finite"):
            validate_embeddings([[float("nan")]], expected_count=1)
        with self.assertRaisesRegex(ValueError, "zero vector"):
            validate_embeddings([[0.0, 0.0]], expected_count=1)
        with self.assertRaisesRegex(ValueError, "dimensions"):
            validate_embeddings([[1.0]], expected_count=1, dimensions=2)


class LocalQdrantTests(unittest.TestCase):
    def test_upsert_is_duplicate_safe_and_search_supports_payload_filters(self):
        chunks = [
            _chunk("source-a", "doc-a", "A synthetic first passage."),
            _chunk("source-b", "doc-b", "A synthetic second passage."),
        ]
        vectors = [[1.0, 0.0], [0.0, 1.0]]
        with tempfile.TemporaryDirectory() as directory:
            store = QdrantVectorStore(
                collection_name="test_chunks",
                path=pathlib.Path(directory) / "qdrant",
                upsert_batch_size=1,
            )
            store.initialize(2)
            store.upsert(chunks, vectors)
            store.upsert(chunks[:1], vectors[:1])
            results = store.search(
                [1.0, 0.0],
                source_ids=["source-a"],
                filters={"language": "en"},
                limit=5,
            )
            info = store.inspect()
            store.close()
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].payload["document_id"], "doc-a")
        self.assertEqual(info["points_count"], 2)
        self.assertEqual(info["vector_size"], 2)

    def test_collection_size_mismatch_fails_clearly(self):
        with tempfile.TemporaryDirectory() as directory:
            store = QdrantVectorStore(
                collection_name="test_chunks",
                path=pathlib.Path(directory) / "qdrant",
            )
            store.initialize(2)
            with self.assertRaisesRegex(ValueError, "has vector size 2"):
                store.initialize(3)


class PipelineIntegrationTests(unittest.TestCase):
    class Embedder:
        def embed(self, texts):
            return [[1.0, float(index + 1)] for index, _ in enumerate(texts)]

    class Store:
        collection_name = "synthetic_collection"

        def __init__(self):
            self.chunks = {}
            self.vectors = {}

        def initialize(self, dimensions):
            self.dimensions = dimensions

        def upsert(self, chunks, vectors):
            for chunk, vector in zip(chunks, vectors):
                self.chunks[chunk.chunk_id] = chunk
                self.vectors[chunk.chunk_id] = vector

    def test_end_to_end_pipeline_is_traceable_and_restartable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            source_catalog_path = root / "source_catalog.yaml"
            catalog = yaml.safe_load(
                (ROOT / "data/sources/source_catalog.yaml").read_text(encoding="utf-8")
            )
            source = catalog["sources"][0]
            source["copyright_status"] = "synthetic_test_fixture"
            source["verification_status"] = "rights_verified"
            source_catalog_path.write_text(
                yaml.safe_dump(catalog, allow_unicode=True), encoding="utf-8"
            )

            document = root / "synthetic.pdf"
            _write_simple_pdf(document, ["A synthetic Seerah event.", "Its continuation."])
            metadata = {
                "document_id": "synthetic-document",
                "source_id": source["source_id"],
                "document_type": "book",
                "title": "Synthetic Seerah document",
                "language": "en",
                "edition": "synthetic fixture",
                "volume": 1,
                "page_start": 1,
                "page_end": 2,
                "chapter_or_section": "Synthetic event",
                "source_url": "unknown",
                "acquired_at": "not_acquired",
                "copyright_status": "synthetic_test_fixture",
                "text_provenance": {
                    "origin": "generated test fixture",
                    "method": "test",
                    "recorded_at": "unknown",
                },
                "verification_notes": "Synthetic test data; not a historical quotation.",
            }
            metadata_path = root / "metadata.json"
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
            store = self.Store()
            pipeline = IngestionPipeline(
                embedding_service=self.Embedder(),
                vector_store=store,
                source_catalog_path=source_catalog_path,
                processed_dir=root / "processed",
                chunks_dir=root / "chunks",
                max_chunk_chars=30,
                overlap_chars=5,
            )

            first_report = pipeline.run(document, metadata_path)
            second_report = pipeline.run(document, metadata_path)
            chunk_lines = [
                json.loads(line)
                for line in pathlib.Path(first_report["chunk_file"])
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            raw_record = json.loads(
                pathlib.Path(first_report["raw_extraction_file"]).read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(first_report["status"], "complete")
        self.assertEqual(first_report["chunk_ids"], second_report["chunk_ids"])
        self.assertIn("input_sha256", first_report)
        self.assertEqual(first_report["chunking"]["max_chars"], 30)
        self.assertIn("python", first_report["tool_versions"])
        self.assertEqual(len(store.chunks), first_report["chunk_count"])
        self.assertTrue(chunk_lines)
        self.assertEqual(chunk_lines[0]["page_start"], 1)
        self.assertEqual(chunk_lines[-1]["page_end"], 2)
        self.assertEqual(chunk_lines[0]["source_id"], source["source_id"])
        self.assertEqual(chunk_lines[0]["document_id"], "synthetic-document")
        self.assertEqual(chunk_lines[0]["edition"], "synthetic fixture")
        self.assertEqual(
            raw_record["document_metadata"]["edition"], "synthetic fixture"
        )
        self.assertEqual(
            raw_record["source_metadata"]["author"], source["author"]
        )
        self.assertEqual(chunk_lines[0]["reliability_status"], "not_assessed")

    def test_unverified_rights_stop_before_extracting_or_indexing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            metadata = {
                "document_id": "unverified",
                "source_id": "ibn_hisham_sirah",
                "document_type": "book",
                "title": "Unverified",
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
                    "origin": "test",
                    "method": "test",
                    "recorded_at": "unknown",
                },
                "verification_notes": "test only",
            }
            metadata_path = root / "metadata.json"
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
            pipeline = IngestionPipeline(
                embedding_service=self.Embedder(),
                vector_store=self.Store(),
                source_catalog_path=ROOT / "data/sources/source_catalog.yaml",
                processed_dir=root / "processed",
                chunks_dir=root / "chunks",
            )
            with self.assertRaisesRegex(ValueError, "usage rights must be explicitly verified"):
                pipeline.run(root / "missing.txt", metadata_path)


class SettingsTests(unittest.TestCase):
    def test_environment_overrides_are_respected_without_configuring_secrets(self):
        with patch.dict(
            "os.environ",
            {
                "SEERAH_DATA_DIR": "/tmp/seerah-data",
                "QDRANT_URL": "http://localhost:6333",
                "QDRANT_API_KEY": "test-only",
                "EMBEDDING_DEVICE": "cpu",
                "EMBEDDING_BATCH_SIZE": "2",
            },
            clear=True,
        ):
            settings = IngestionSettings.from_env()
        self.assertEqual(settings.processed_dir, pathlib.Path("/tmp/seerah-data/processed"))
        self.assertEqual(settings.qdrant_url, "http://localhost:6333")
        self.assertEqual(settings.qdrant_api_key, "test-only")
        self.assertEqual(settings.embedding_device, "cpu")
        self.assertEqual(settings.embedding_batch_size, 2)

    def test_invalid_batch_size_is_rejected(self):
        with patch.dict("os.environ", {"EMBEDDING_BATCH_SIZE": "0"}, clear=True):
            with self.assertRaisesRegex(ValueError, "positive integer"):
                IngestionSettings.from_env()


if __name__ == "__main__":
    unittest.main()
