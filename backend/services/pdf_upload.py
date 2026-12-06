import os
import signal
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

import anyio
from fastapi import HTTPException, Request
from python_multipart.exceptions import MultipartParseError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from services import pdf_worker

MAX_BODY_BYTES = pdf_worker.MAX_FILE_BYTES + 64 * 1024
upload_slots = BoundedSemaphore(2)


@contextmanager
def upload_slot():
    if not upload_slots.acquire(blocking=False):
        raise HTTPException(503, "PDF upload capacity reached")
    try:
        yield
    finally:
        upload_slots.release()


class UploadLimit(MultiPartException):
    pass


class PDFFormParser(MultiPartParser):
    """Starlette's max_part_size applies only to text fields."""
    file_bytes = 0
    complete = False

    def on_part_data(self, data, start, end):
        if self._current_part.file is not None:
            self.file_bytes += end - start
            if self.file_bytes > pdf_worker.MAX_FILE_BYTES:
                raise UploadLimit("PDF too large")
        super().on_part_data(data, start, end)

    def on_end(self):
        self.complete = True
        super().on_end()

    def close_files(self):
        # Also clean partially parsed forms after disconnect, cancellation or timeout.
        for spool in self._files_to_close_on_error:
            spool.close()


def extract_text(upload):
    with TemporaryDirectory() as directory:
        output = Path(directory) / "text"
        try:
            result = subprocess.run(
                [sys.executable, "-I", pdf_worker.__file__, str(output)],
                stdin=upload.file, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=15, check=False,
                env={key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP")
                     if key in os.environ},
            )
        except subprocess.TimeoutExpired:
            raise HTTPException(413, "PDF processing limit exceeded") from None
        if result.returncode == 2:
            raise HTTPException(422, "Invalid or unsupported PDF")
        if result.returncode in (3, -getattr(signal, "SIGXCPU", 24)):
            raise HTTPException(413, "PDF processing limit exceeded")
        if result.returncode or not output.is_file():
            raise HTTPException(500, "PDF processing failed")
        text = output.read_text(encoding="utf-8")
        if not text.strip():
            raise HTTPException(422, "PDF has no extractable text")
        return text


async def read_pdf(request: Request):
    if request.headers.get("content-type", "").partition(";")[0].lower() != "multipart/form-data":
        raise HTTPException(415, "Expected a multipart PDF upload")

    async def bounded_stream():
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_BODY_BYTES:
                raise UploadLimit("Upload too large")
            yield chunk

    parser = PDFFormParser(request.headers, bounded_stream(), max_files=1, max_fields=8, max_part_size=8192)
    try:
        with anyio.fail_after(30):
            form = await parser.parse()
        upload = form.get("file")
        if not parser.complete or not isinstance(upload, UploadFile) or not upload.filename:
            raise HTTPException(422, "Expected a complete PDF file")
        if (upload.content_type or "").partition(";")[0].lower() != "application/pdf":
            raise HTTPException(415, "Expected application/pdf")
        signature = await upload.read(5)
        if not signature:
            raise HTTPException(422, "Empty PDF")
        if signature != b"%PDF-":
            raise HTTPException(415, "Invalid PDF signature")
        await upload.seek(0)
        return upload.filename, await run_in_threadpool(extract_text, upload)
    except UploadLimit:
        raise HTTPException(413, "PDF upload exceeds size limit") from None
    except (MultiPartException, MultipartParseError):
        raise HTTPException(422, "Invalid multipart upload") from None
    except TimeoutError:
        raise HTTPException(408, "Upload timed out") from None
    finally:
        parser.close_files()
