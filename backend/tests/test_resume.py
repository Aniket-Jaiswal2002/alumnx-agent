"""Reading resumes. Every resume here is made up."""
import asyncio
import io
import time
import zipfile

import pytest
from docx import Document
from pypdf import PdfReader, PdfWriter

from app.jobs import resume
from app.jobs.reader import MAX_BYTES, ResumeError, extract_text
from app.privacy import redact

LINES = [
    "ASHA TESTPERSON", "asha.test@example.com | +91 98765 43210 | linkedin.com/in/asha-test", "AI engineer, 2021 - 2024",
    "Built a document search service with Python 3.11, FastAPI and LangChain.", "Skills: Python, FastAPI, RAG, Docker, PostgreSQL",
]


def make_pdf(lines, password=None):
    """A real one-page PDF, written by hand so tests need no PDF library that draws text."""
    text = "BT /F1 11 Tf 40 780 Td 16 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(text)} >>\nstream\n{text}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode()
    table = "".join(f"{o:010} 00000 n \n" for o in offsets)
    out += f"xref\n0 6\n0000000000 65535 f \n{table}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF".encode()
    if password is None:
        return out
    writer, locked = PdfWriter(clone_from=PdfReader(io.BytesIO(out))), io.BytesIO()
    writer.encrypt(password, algorithm="RC4-128")
    writer.write(locked)
    return locked.getvalue()


def make_docx(lines):
    doc, out = Document(), io.BytesIO()
    for line in lines[:-1]:
        doc.add_paragraph(line)
    doc.add_table(1, 1).cell(0, 0).text = lines[-1]  # many resumes keep skills in a table
    doc.save(out)
    return out.getvalue()


@pytest.mark.parametrize("data", [make_pdf(LINES), make_docx(LINES)], ids=["pdf", "docx"])
def test_pdf_and_word_files_are_read(data):
    text = extract_text(data)
    assert "FastAPI" in text and "PostgreSQL" in text


def zipped(name, content=b"x"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, content)
    return out.getvalue()


@pytest.mark.parametrize("data, says", [
    (make_pdf([]), "couldn't read any text"), (make_docx(["Hi", ""]), "couldn't read any text"),
    (make_pdf(LINES, password="secret"), "password"), (b"MZ\x90 program", "PDF or Word"), (zipped("a.txt"), "PDF or Word"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1 old word", "older Word"), (b"", "empty"), (b"%PDF-1.4 broken", "couldn't open"),
    (b"%PDF-" + b"0" * MAX_BYTES, "5 MB"), (zipped("word/document.xml", b" " * 30_000_000), "couldn't open"),
], ids=["scan", "almost empty", "locked", "exe", "zip", "doc", "empty", "broken", "too big", "zip bomb"])
def test_each_bad_file_has_its_own_message(data, says):
    with pytest.raises(ResumeError, match=says):
        extract_text(data)


def test_contact_details_are_removed_and_the_rest_stays():
    text = redact("a.b@x.com, +91 98765 43210, 9876543210, linkedin.com/in/x, https://github.com/x/y\n2019 - 2023, 2019-2023 2015-2019, 01.2019-03.2021, Python 3.11")
    for gone in ("a.b@x.com", "98765", "9876543210", "linkedin.com", "github.com"):
        assert gone not in text
    for kept in ("2019 - 2023", "2019-2023 2015-2019", "01.2019-03.2021", "Python 3.11"):
        assert kept in text


def test_dates_next_to_numbers_stay():
    for text in ("2019-2021 10 projects", "12/05/2019 - 14/06/2021", "2021-03-15 2022-04-16"):
        assert redact(text) == text


def test_redacting_a_huge_unbroken_text_is_fast():
    started = time.monotonic()
    redact("a" * 200_000)
    redact("a." * 100_000)
    assert time.monotonic() - started < 1


async def test_a_file_that_takes_too_long_is_stopped(monkeypatch):
    monkeypatch.setattr(resume, "READ_SECONDS", 0.01)
    with pytest.raises(ResumeError, match="took too long"):
        await resume.read_file(make_pdf(LINES))


async def test_a_file_is_read_in_a_separate_process_without_our_secrets(monkeypatch):
    seen, real = {}, asyncio.create_subprocess_exec

    async def spy(*args, **kwargs):
        seen.update(kwargs)
        return await real(*args, **kwargs)
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spy)
    assert "FastAPI" in await resume.read_file(make_docx(LINES))
    assert "GEMINI_API_KEY" not in seen["env"]
    with pytest.raises(ResumeError, match="password"):
        await resume.read_file(make_pdf(LINES, password="secret"))
