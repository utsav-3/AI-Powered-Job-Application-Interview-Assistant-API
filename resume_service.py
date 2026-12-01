"""PDF validation and text extraction for résumé uploads (pure, no DB).

Known limitations: raw stream decompression is bounded only by pypdf's own
limits; text extraction aborts as soon as the running text exceeds
MAX_TEXT_CHARS, but the bytes of one content stream are decoded first.
"""
import io
from dataclasses import dataclass

from pypdf import PdfReader

MAX_PAGES = 20
MAX_TEXT_CHARS = 50_000
CHUNK = 64 * 1024
_LEAD = bytes([0xEF, 0xBB, 0xBF, 0x20, 9, 10, 13, 12, 0])
MIN_TEXT_CHARS = 20


class ResumeError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class _TextTooLong(Exception):
    pass


@dataclass(frozen=True)
class ExtractedResume:
    text: str
    pages: int


def _too_large(max_bytes: int) -> ResumeError:
    return ResumeError(413, f"File too large (max {max_bytes // (1024 * 1024)} MB)")


async def read_upload_bounded(upload, max_bytes: int) -> bytes:
    buf = bytearray()
    while True:
        chunk = await upload.read(CHUNK)
        if not chunk:
            break
        buf += chunk
        if len(buf) > max_bytes:
            raise _too_large(max_bytes)
    return buf  # bytearray: avoids a second full copy


def _looks_like_pdf(data: bytes) -> bool:
    window = data[: 1024 + 5]
    return window.lstrip(_LEAD).startswith(b"%PDF-")


def extract_resume_text(
    data: bytes, content_type: str | None, filename: str | None, max_bytes: int
) -> ExtractedResume:
    if len(data) > max_bytes:
        raise _too_large(max_bytes)

    ct = (content_type or "").split(";")[0].strip().lower()
    if ct not in ("", "application/pdf", "application/octet-stream") or not _looks_like_pdf(data):
        raise ResumeError(415, "File must be a PDF")

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            # Permission-only encryption (empty user password) is readable;
            # a real user password, or a missing crypto backend, is not.
            if not reader.decrypt(""):
                raise ResumeError(422, "Could not read PDF")
        pages = len(reader.pages)
        if pages > MAX_PAGES:
            raise ResumeError(422, f"PDF has too many pages (max {MAX_PAGES})")
        parts: list[str] = []
        seen = [0]

        def visitor(text, cm, tm, font_dict, font_size):
            seen[0] += len(text)
            if seen[0] > MAX_TEXT_CHARS:
                raise _TextTooLong

        for page in reader.pages:
            parts.append(page.extract_text(visitor_text=visitor) or "")
            if sum(map(len, parts)) + len(parts) - 1 > MAX_TEXT_CHARS:
                raise _TextTooLong
        text = "\n".join(parts)
    except _TextTooLong:
        raise ResumeError(422, "Résumé text too long") from None
    except ResumeError:
        raise
    except Exception as exc:  # pypdf errors, ValueError/KeyError/TypeError, recursion
        raise ResumeError(422, "Could not read PDF") from exc

    if len("".join(text.split())) < MIN_TEXT_CHARS:
        raise ResumeError(422, "No extractable text in PDF")
    if len(text) > MAX_TEXT_CHARS:
        raise ResumeError(422, "Résumé text too long")
    return ExtractedResume(text=text, pages=pages)
