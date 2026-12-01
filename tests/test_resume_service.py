import asyncio
import io

import pytest
from pypdf import PdfReader, PdfWriter

import resume_service
from resume_service import CHUNK, ResumeError, extract_resume_text, read_upload_bounded
from tests.pdf_builder import make_pdf

MAX = 5 * 1024 * 1024
GOOD = "Python developer with FastAPI and PostgreSQL"


def extract(data, ct="application/pdf", name="cv.pdf", max_bytes=MAX):
    return extract_resume_text(data, ct, name, max_bytes)


def err(data, **kw):
    with pytest.raises(ResumeError) as e:
        extract(data, **kw)
    return e.value


def test_good_pdf():
    r = extract(make_pdf([GOOD]))
    assert "FastAPI" in r.text
    assert r.pages == 1


def test_escaped_chars_roundtrip():
    r = extract(make_pdf([r"C (lang) back\slash developer text"]))
    assert "(lang)" in r.text
    assert "back\\slash" in r.text


def test_octet_stream_with_valid_bytes_accepted():
    assert extract(make_pdf([GOOD]), ct="application/octet-stream").pages == 1


def test_no_content_type_accepted():
    assert extract(make_pdf([GOOD]), ct=None, name=None).pages == 1


def test_leading_whitespace_allowed():
    assert extract(b"\n  " + make_pdf([GOOD])).pages == 1


def test_not_pdf_bytes():
    e = err(b"hello")
    assert (e.status_code, e.detail) == (415, "File must be a PDF")


@pytest.mark.parametrize("ct", ["image/png", "text/plain"])
def test_wrong_content_type(ct):
    e = err(make_pdf([GOOD]), ct=ct)
    assert (e.status_code, e.detail) == (415, "File must be a PDF")


def test_too_large():
    e = err(b"x" * (MAX + 1))
    assert (e.status_code, e.detail) == (413, "File too large (max 5 MB)")


def test_too_large_mb_from_max_bytes():
    e = err(b"x" * (2 * 1024 * 1024 + 1), max_bytes=2 * 1024 * 1024)
    assert e.detail == "File too large (max 2 MB)"


def test_garbage_pdf():
    e = err(b"%PDF-1.4 garbage")
    assert (e.status_code, e.detail) == (422, "Could not read PDF")


def test_no_text():
    e = err(make_pdf([""]))
    assert (e.status_code, e.detail) == (422, "No extractable text in PDF")


def test_too_many_pages():
    e = err(make_pdf([GOOD] * 21))
    assert (e.status_code, e.detail) == (422, "PDF has too many pages (max 20)")


def test_twenty_pages_ok():
    assert extract(make_pdf([GOOD] * 20)).pages == 20


def test_encrypted():
    w = PdfWriter()
    w.append(PdfReader(io.BytesIO(make_pdf([GOOD]))))
    w.encrypt("pw")
    buf = io.BytesIO()
    w.write(buf)
    e = err(buf.getvalue())
    assert (e.status_code, e.detail) == (422, "Could not read PDF")


def test_text_too_long():
    big = "\n".join(["x" * 100] * 40)  # 4000+ chars/page
    e = err(make_pdf([big] * 14))  # ~57,000 chars
    assert (e.status_code, e.detail) == (422, "Résumé text too long")


def test_text_too_long_stops_extracting(monkeypatch):
    from pypdf import PageObject

    calls = []
    orig = PageObject.extract_text

    def spy(self, *a, **k):
        calls.append(1)
        return orig(self, *a, **k)

    monkeypatch.setattr(PageObject, "extract_text", spy)
    huge = "\n".join(["x" * 100] * 600)  # > 50,000 chars on one page
    e = err(make_pdf([huge, GOOD, GOOD]))
    assert (e.status_code, e.detail) == (422, "Résumé text too long")
    assert len(calls) == 1


def test_bom_prefixed_pdf_accepted():
    assert extract(bytes([0xEF, 0xBB, 0xBF]) + make_pdf([GOOD])).pages == 1


def test_whitespace_prefix_boundary():
    pdf = make_pdf([GOOD])
    assert extract(b" " * 1024 + pdf).pages == 1
    e = err(b" " * 1025 + pdf)
    assert e.status_code == 415


def test_corrupt_body_is_422():
    pdf = make_pdf([GOOD])
    mid = len(pdf) // 2
    bad = pdf[:mid] + b"\x00garbage\xff" * 20 + pdf[mid + 160:]
    e = err(bad)
    assert e.status_code == 422


class FakeUpload:
    def __init__(self, total):
        self.remaining = total
        self.read_bytes = 0

    async def read(self, n):
        k = min(n, self.remaining)
        self.remaining -= k
        self.read_bytes += k
        return b"a" * k


def test_read_upload_bounded_stops_early():
    up = FakeUpload(50 * 1024 * 1024)
    with pytest.raises(ResumeError) as e:
        asyncio.run(read_upload_bounded(up, MAX))
    assert (e.value.status_code, e.value.detail) == (413, "File too large (max 5 MB)")
    assert up.read_bytes <= MAX + CHUNK


def test_read_upload_bounded_ok():
    up = FakeUpload(1000)
    assert len(asyncio.run(read_upload_bounded(up, MAX))) == 1000


def test_constants():
    assert resume_service.MAX_PAGES == 20
    assert resume_service.MAX_TEXT_CHARS == 50_000
    assert CHUNK == 64 * 1024


def test_single_huge_page_aborts_mid_extraction(monkeypatch):
    from pypdf import PageObject

    huge = "\n".join(["x" * 100] * 600)
    data = make_pdf([huge])
    full = []
    PageObject_extract = PageObject.extract_text
    page = PdfReader(io.BytesIO(data)).pages[0]
    PageObject_extract(page, visitor_text=lambda *a, **k: full.append(1))

    calls = []

    def spy(self, *a, visitor_text=None, **k):
        def wrapped(*args, **kw):
            calls.append(1)
            return visitor_text(*args, **kw)

        return PageObject_extract(self, *a, visitor_text=wrapped, **k)

    monkeypatch.setattr(PageObject, "extract_text", spy)
    e = err(data)
    assert e.detail == "Résumé text too long"
    assert 0 < len(calls) < len(full)


def _encrypted(user_pw, owner_pw):
    w = PdfWriter()
    w.append(PdfReader(io.BytesIO(make_pdf([GOOD]))))
    w.encrypt(user_pw, owner_pw)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_permission_only_encrypted_pdf_is_read():
    r = extract(_encrypted("", "owner"))
    assert "FastAPI" in r.text


def test_user_password_pdf_rejected():
    e = err(_encrypted("pw", "owner"))
    assert (e.status_code, e.detail) == (422, "Could not read PDF")


def test_decrypt_dependency_missing_is_422(monkeypatch):
    def boom(self, password):
        raise ImportError("cryptography missing")

    monkeypatch.setattr(PdfReader, "decrypt", boom)
    e = err(_encrypted("", "owner"))
    assert (e.status_code, e.detail) == (422, "Could not read PDF")
