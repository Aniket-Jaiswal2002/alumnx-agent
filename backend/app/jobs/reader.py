"""Gets the text out of a resume file. It runs as its own small program, so a bad file can't slow down or crash the app.

It uses nothing else from the app: it starts quickly, and has no keys or database address to leak.
"""
import io
import re
import sys
import zipfile
from xml.etree import ElementTree

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES, MAX_TEXT, MIN_CHARS = 15, 40_000, 100
MAX_XML = 5 * 1024 * 1024  # a small Word file can unpack into a huge one
MEMORY = 300 * 1024 * 1024
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
REFUSED = 3  # exit code: the output is a message for the user

NO_TEXT = "I couldn't read any text in that file. Please upload a PDF or Word file with selectable text."
WRONG_TYPE = "That file isn't a PDF or Word document. Please upload your resume as a PDF or .docx file."
TOO_BIG = "That file is over 5 MB. Please upload a smaller one."
DAMAGED = "I couldn't open that file. It may be damaged. Please upload a new copy."


class ResumeError(Exception):
    """The message is safe to show to the user."""


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ResumeError("That PDF is locked with a password. Please upload a copy without one.")
    text = ""
    for page in reader.pages[:MAX_PAGES]:
        text += (page.extract_text() or "") + "\n"
        if len(text) > MAX_TEXT:
            break
    return text


def _docx(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if "word/document.xml" not in z.namelist():
            raise ResumeError(WRONG_TYPE)
        if z.getinfo("word/document.xml").file_size > MAX_XML:
            raise ValueError("unpacks to too much")
        text = ""
        with z.open("word/document.xml") as xml:
            for _, part in ElementTree.iterparse(xml):  # tables included
                if part.tag == WORD + "t":
                    text += part.text or ""
                elif part.tag in (WORD + "p", WORD + "br"):
                    text += "\n"
                elif part.tag == WORD + "tab":
                    text += " "
                if part.tag == WORD + "p":
                    part.clear()
                if len(text) > MAX_TEXT:
                    break
    return text


def extract_text(data: bytes) -> str:
    """The type comes from the contents. A file name can say anything."""
    if not data:
        raise ResumeError("That file is empty. Please choose another one.")
    if len(data) > MAX_BYTES:
        raise ResumeError(TOO_BIG)
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise ResumeError("That's an older Word format. Please save it as .docx or PDF and upload it again.")
    read = _pdf if b"%PDF-" in data[:1024] else _docx if data.startswith(b"PK") else None
    if read is None:
        raise ResumeError(WRONG_TYPE)
    try:
        text = read(data)
    except ResumeError:
        raise
    except Exception as e:  # these libraries raise many kinds of error on damaged files, MemoryError included
        raise ResumeError(DAMAGED) from e
    text = re.sub(r"[ \t]+", " ", text.replace("\x00", "")).strip()[:MAX_TEXT]
    if len(text) < MIN_CHARS:
        raise ResumeError(NO_TEXT)
    return text


if __name__ == "__main__":
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    except ImportError:  # Windows, which is only used for development
        pass
    try:
        out, code = extract_text(sys.stdin.buffer.read()), 0
    except ResumeError as e:
        out, code = str(e), REFUSED
    sys.stdout.buffer.write(out.encode("utf-8", "replace"))
    sys.stdout.flush()
    sys.exit(code)
