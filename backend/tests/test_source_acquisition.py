from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request

from backend.app.services.source_acquisition import (
    SourceAcquisitionError,
    download_source,
)


class FakeResponse:
    def __init__(
        self,
        body: bytes,
        *,
        status: int = 200,
        content_type: str = "application/pdf",
        content_range: str | None = None,
        url: str = "https://downloads.example/book.pdf",
    ) -> None:
        self._body = body
        self.status = status
        self._offset = 0
        self.headers = {"Content-Type": content_type}
        if content_range is not None:
            self.headers["Content-Range"] = content_range
        self._url = url

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args) -> None:
        return None

    def geturl(self) -> str:
        return self._url

    def getcode(self) -> int:
        return self.status

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            size = len(self._body) - self._offset
        result = self._body[self._offset : self._offset + size]
        self._offset += len(result)
        return result


def permitted_source(
    *,
    url: str = "https://downloads.example/book.pdf",
    file_format: str = "pdf",
    expected_hash: str | None = None,
) -> dict:
    return {
        "source_id": "test_source",
        "copyright_status": "license_verified",
        "verification_status": "rights_verified",
        "acquisition": {
            "direct_download_url": url,
            "file_format": file_format,
            "download_status": "available",
            "sha256": expected_hash,
        },
    }


class SourceAcquisitionTests(unittest.TestCase):
    def test_rights_gate_blocks_download_before_network_access(self) -> None:
        source = permitted_source()
        source["copyright_status"] = "not_verified"

        def unexpected_opener(*args, **kwargs):
            self.fail("network must not be accessed before rights are cleared")

        with tempfile.TemporaryDirectory() as directory:
            result = download_source(
                source,
                Path(directory),
                opener=unexpected_opener,
            )
        self.assertEqual(result.status, "blocked_rights")
        self.assertIsNone(result.local_file)

    def test_manual_access_status_blocks_download(self) -> None:
        source = permitted_source()
        source["acquisition"]["download_status"] = "requires_manual_access"

        def unexpected_opener(*args, **kwargs):
            self.fail("manual-access links must not be fetched automatically")

        with tempfile.TemporaryDirectory() as directory:
            result = download_source(
                source,
                Path(directory),
                opener=unexpected_opener,
            )
        self.assertEqual(result.status, "blocked_access")

    def test_rejects_non_http_url(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(SourceAcquisitionError, "HTTP\\(S\\)"):
                download_source(
                    permitted_source(url="file:///tmp/book.pdf"),
                    Path(directory),
                    opener=lambda *args, **kwargs: self.fail("invalid URL was fetched"),
                )

    def test_downloads_signature_validated_pdf_and_records_sha256(self) -> None:
        content = b"%PDF-1.7\nsynthetic test document"
        with tempfile.TemporaryDirectory() as directory:
            result = download_source(
                permitted_source(expected_hash=hashlib.sha256(content).hexdigest()),
                Path(directory),
                opener=lambda request, timeout: FakeResponse(content),
            )
            self.assertEqual(result.status, "downloaded")
            self.assertEqual(result.sha256, hashlib.sha256(content).hexdigest())
            self.assertEqual(Path(result.local_file).read_bytes(), content)

    def test_retries_temporary_http_failure(self) -> None:
        content = b"%PDF-1.7\nsynthetic test document"
        calls = 0

        def opener(request: Request, timeout: float):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise HTTPError(request.full_url, 503, "temporary", None, None)
            return FakeResponse(content)

        with tempfile.TemporaryDirectory() as directory:
            result = download_source(
                permitted_source(),
                Path(directory),
                retries=1,
                retry_backoff_seconds=0,
                opener=opener,
            )
        self.assertEqual(result.status, "downloaded")
        self.assertEqual(calls, 2)

    def test_http_403_is_reported_without_access_bypass(self) -> None:
        calls = 0

        def opener(request: Request, timeout: float):
            nonlocal calls
            calls += 1
            raise HTTPError(request.full_url, 403, "forbidden", None, None)

        with tempfile.TemporaryDirectory() as directory:
            result = download_source(
                permitted_source(),
                Path(directory),
                retries=4,
                retry_backoff_seconds=0,
                opener=opener,
            )
        self.assertEqual(result.status, "failed")
        self.assertEqual(calls, 1)
        self.assertIn("HTTP 403", result.message)

    def test_rejects_unexpected_content_type(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = download_source(
                permitted_source(),
                Path(directory),
                opener=lambda request, timeout: FakeResponse(
                    b"<html>not a PDF</html>",
                    content_type="text/html",
                ),
            )
            self.assertEqual(result.status, "failed")
            self.assertIsNone(result.local_file)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_rejects_html_error_body_disguised_as_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = download_source(
                permitted_source(),
                Path(directory),
                opener=lambda request, timeout: FakeResponse(
                    b"<!doctype html><html>forbidden</html>"
                ),
            )
            self.assertEqual(result.status, "failed")
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_resumes_partial_download_only_for_matching_range(self) -> None:
        content = b"%PDF-1.7\nsynthetic test document"
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            (output / ".test_source-book.pdf.part").write_bytes(content[:5])

            def opener(request: Request, timeout: float):
                self.assertEqual(request.get_header("Range"), "bytes=5-")
                return FakeResponse(
                    content[5:],
                    status=206,
                    content_range=f"bytes 5-{len(content) - 1}/{len(content)}",
                )

            result = download_source(
                permitted_source(),
                output,
                opener=opener,
            )
            self.assertEqual(Path(result.local_file).read_bytes(), content)
            self.assertFalse((output / ".test_source-book.pdf.part").exists())

    def test_rejects_mismatched_resume_range(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            partial = output / ".test_source-book.pdf.part"
            partial.write_bytes(b"%PDF-")
            result = download_source(
                permitted_source(),
                output,
                opener=lambda request, timeout: FakeResponse(
                    b"1.7\nbody",
                    status=206,
                    content_range="bytes 0-7/8",
                ),
            )
            self.assertEqual(result.status, "failed")
            self.assertIn("invalid resume range", result.message)
            self.assertEqual(partial.read_bytes(), b"%PDF-")

    def test_rejects_incomplete_resume_range(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            partial = output / ".test_source-book.pdf.part"
            partial.write_bytes(b"%PDF-")
            result = download_source(
                permitted_source(),
                output,
                opener=lambda request, timeout: FakeResponse(
                    b"1.7\n",
                    status=206,
                    content_range="bytes 5-100/101",
                ),
            )

        self.assertEqual(result.status, "failed")
        self.assertIn("incomplete resume range", result.message)

    def test_reuses_duplicate_content_without_overwriting(self) -> None:
        content = b"%PDF-1.7\nsame document"
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            existing = output / "previous-copy.pdf"
            existing.write_bytes(content)
            result = download_source(
                permitted_source(),
                output,
                opener=lambda request, timeout: FakeResponse(content),
            )
            self.assertEqual(Path(result.local_file), existing)
            self.assertEqual(len(list(output.glob("*.pdf"))), 1)

    def test_refuses_to_overwrite_existing_destination(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            target = output / "test_source-book.pdf"
            target.write_bytes(b"existing")
            with self.assertRaisesRegex(SourceAcquisitionError, "refusing to overwrite"):
                download_source(
                    permitted_source(),
                    output,
                    opener=lambda *args, **kwargs: self.fail("existing file was fetched"),
                )

    def test_reuses_existing_validated_file_without_catalog_hash(self) -> None:
        content = b"%PDF-1.7\npreviously downloaded document"
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            target = output / "test_source-book.pdf"
            target.write_bytes(content)
            result = download_source(
                permitted_source(),
                output,
                opener=lambda *args, **kwargs: self.fail("existing file was fetched"),
            )

        self.assertEqual(result.status, "downloaded")
        self.assertEqual(result.sha256, hashlib.sha256(content).hexdigest())
        self.assertIn("no network request", result.message)

    def test_refuses_existing_file_that_mismatches_catalog_hash(self) -> None:
        content = b"%PDF-1.7\nexisting document"
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            (output / "test_source-book.pdf").write_bytes(content)
            source = permitted_source(expected_hash="0" * 64)
            with self.assertRaisesRegex(SourceAcquisitionError, "SHA-256"):
                download_source(
                    source,
                    output,
                    opener=lambda *args, **kwargs: self.fail("existing file was fetched"),
                )

    def test_downloads_utf8_txt(self) -> None:
        content = "نص عربي تجريبي".encode("utf-8")
        with tempfile.TemporaryDirectory() as directory:
            result = download_source(
                permitted_source(
                    url="https://downloads.example/book.txt",
                    file_format="txt",
                ),
                Path(directory),
                opener=lambda request, timeout: FakeResponse(
                    content,
                    content_type="text/plain",
                    url="https://downloads.example/book.txt",
                ),
            )
            self.assertEqual(Path(result.local_file).read_bytes(), content)

    def test_txt_validation_allows_long_leading_whitespace(self) -> None:
        content = b" " * 2048 + "نص عربي".encode("utf-8")
        with tempfile.TemporaryDirectory() as directory:
            result = download_source(
                permitted_source(
                    url="https://downloads.example/book.txt",
                    file_format="txt",
                ),
                Path(directory),
                opener=lambda request, timeout: FakeResponse(
                    content,
                    content_type="text/plain",
                    url="https://downloads.example/book.txt",
                ),
            )
            self.assertEqual(Path(result.local_file).read_bytes(), content)

    def test_txt_validation_rejects_invalid_utf8_after_valid_text(self) -> None:
        content = "نص عربي".encode("utf-8") + b"\xff"
        with tempfile.TemporaryDirectory() as directory:
            result = download_source(
                permitted_source(
                    url="https://downloads.example/book.txt",
                    file_format="txt",
                ),
                Path(directory),
                opener=lambda request, timeout: FakeResponse(
                    content,
                    content_type="text/plain",
                    url="https://downloads.example/book.txt",
                ),
            )
            self.assertEqual(result.status, "failed")
            self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
