import re
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

KB_PATH = Path(__file__).resolve().parents[2] / "kb" / "alumnx-kb-2026-12-29.txt"

# Section headings have two spaces after the number. Numbered lists have one.
HEADING = re.compile(r"^\s*(\d\.\d?)\s{2,}(\S.*)$")
MIN_QUOTE = 8
STOPWORDS = set(
    "a about alumnx am an and any are as at be by can do does for from give have how i in is it me my of on or our "
    "please tell that the their them there this to us was we what when where which who will with you your".split()
)


class Section(NamedTuple):
    id: str
    title: str
    text: str


def load_sections(path: Path = KB_PATH) -> dict[str, Section]:
    found: list[tuple[str, str, list[str]]] = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if m := HEADING.match(line):
            found.append(("S" + m[1].rstrip("."), m[2].strip(), []))
        elif found and line.strip():
            found[-1][2].append(line.strip())
    return {id: Section(id, title, "\n".join(lines)) for id, title, lines in found}


def kb_prompt(sections: dict[str, Section]) -> str:
    return "\n\n".join(f"[{s.id}] {s.title}\n{s.text}" for s in sections.values())


def _plain(text: str) -> str:
    text = text.translate(str.maketrans("‘’“”–—", "''\"\"--")).lower()
    return " ".join(text.split())


def check_citation(sections: dict[str, Section], section_ids: Iterable[str], quote: str) -> list[str]:
    """Return the cited sections that exist, or [] unless the quote really appears in one of them."""
    needle = _plain(quote)
    cited = [sections[i] for i in dict.fromkeys(section_ids) if i in sections]
    if len(needle) < MIN_QUOTE:
        return []
    if any(needle in _plain(f"{s.title} {s.text}") for s in cited):
        return [s.id for s in cited]
    children = [s for s in sections.values() if any(s.id.startswith(c.id + ".") for c in cited)]
    return [s.id for s in children if needle in _plain(f"{s.title} {s.text}")][:1]


def _words(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", _plain(text))
    return [w.rstrip("s") if len(w) > 3 else w for w in words if w not in STOPWORDS]


def closest_section(sections: dict[str, Section], question: str) -> Section | None:
    """Keyword match used only when no model is available."""
    asked = set(_words(question))

    def score(s: Section) -> int:
        title, text = set(_words(s.title)), set(_words(s.text))
        return len(asked & (title | text)) + 2 * len(asked & title)

    best = max(sections.values(), key=score)
    matched = asked & set(_words(f"{best.title} {best.text}"))
    return best if len(matched) >= 2 else None
