import re
from collections import Counter
from collections.abc import Iterable
from math import log
from pathlib import Path
from typing import NamedTuple

KB_PATH = Path(__file__).resolve().parents[2] / "kb" / "alumnx-kb-2026-12-29.txt"

# Section headings have two spaces after the number. Numbered lists have one.
HEADING = re.compile(r"^\s*(\d\.\d?)\s{2,}(\S.*)$")
MIN_QUOTE_WORDS = 4
EXCERPT_CHARS = 900
STOPWORDS = set(
    "a about alumnx am an and any are as at be by can do does for from give have how i in is it me my next of on or our "
    "please should start tell that the their them there this to us was we what when where which who will with you your".split()
)

SYNONYMS = {"cost": "fee", "price": "fee", "pricing": "fee", "charge": "fee", "teache": "teach", "taught": "teach", "prepare": "preparation", "instructor": "teach"}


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


def contains(text: str, needle: str) -> bool:
    """Whole words and whole numbers only, so that "5,000" is not found inside "25,000"."""
    pattern = rf"(?<!\w)(?<!\d[.,]){re.escape(_plain(needle))}(?!\w|[.,]\d)"
    return re.search(pattern, _plain(text)) is not None


def _contains(section: Section, needle: str) -> bool:
    return contains(f"{section.title} {section.text}", needle)


def _proves_something(quote: str) -> bool:
    """A short quote counts only if it holds a figure or an address."""
    return len(quote.split()) >= MIN_QUOTE_WORDS or (len(quote) > 4 and re.search(r"[\d@]", quote) is not None)


def check_citation(sections: dict[str, Section], section_ids: Iterable[str], quote: str) -> list[str]:
    return judge_citation(sections, section_ids, quote)[0]


def _backs(section: Section, part: str) -> bool:
    """The part is there as written, or it is two real pieces run together, as models do with table rows.

    Each piece must pass on its own, so a real piece never carries an invented one.
    """
    def real(words: list[str]) -> bool:
        piece = " ".join(words).strip(" -")
        return _proves_something(piece) and _contains(section, piece)

    words = part.split()
    return _contains(section, part) or any(real(words[:i]) and real(words[i:]) for i in range(1, len(words)))


def _strip(part: str) -> str:
    return re.sub(r"^(an?|the) ", "", part.strip(" \"'*•."))


def _split(quote: str, section: Section | None = None) -> list[str]:
    """The parts of a quote joined with "..." or "|". A "|" that the section itself has there joins nothing."""
    parts = []
    for piece in re.split(r"\.{3,}|…", _plain(quote)):
        cells = [c for cell in piece.split("|") if (c := _strip(cell))]
        while cells:
            size = next(
                (n for n in range(len(cells), 1, -1) if section and _contains(section, " | ".join(cells[:n]))), 1
            )
            parts.append(" | ".join(cells[:size]))
            cells = cells[size:]
    return parts


def holds_quote(section: Section, quote: str) -> bool:
    """Every part of the quote is in this section and long enough to prove something."""
    parts = _split(quote, section)
    return bool(parts) and all(_proves_something(p) and _backs(section, p) for p in parts)


def judge_citation(sections: dict[str, Section], section_ids: Iterable[str], quote: str) -> tuple[list[str], str]:
    """Return the sections that back the quote and a reason code.

    There are none unless the quote really appears in a cited section, its parent or a child.

    A quote may join parts with "..." or "|". Then every part must pass on its own and be in the same section.
    """
    if not _split(quote):
        return [], "no_quote"
    ids = dict.fromkeys("S" + m[0] for i in section_ids if (m := re.search(r"\d(\.\d)?", i)))
    cited = [sections[i] for i in ids if i in sections]
    if any(holds_quote(s, quote) for s in cited):
        return [s.id for s in cited], "quote_found"
    related = [
        s for s in sections.values() if any(s.id.startswith(c.id + ".") or c.id.startswith(s.id + ".") for c in cited)
    ]
    if found := [s.id for s in related if holds_quote(s, quote)][:1]:
        return found, "quote_found_nearby"
    if not all(_proves_something(p) for p in _split(quote)):
        return [], "quote_too_short"
    return [], "quote_not_found" if cited else "no_such_section"


def words(text: str) -> list[str]:
    kept = (w.rstrip("s") if len(w) > 3 else w for w in re.findall(r"[a-z0-9]+", _plain(text)) if w not in STOPWORDS)
    return [SYNONYMS.get(w, w) for w in kept]


def closest_excerpt(sections: dict[str, Section], question: str) -> tuple[Section, str] | None:
    """Keyword match used only when no model is available: the best section, cut to the lines that match best."""
    asked = set(words(question))
    titles = {id: set(words(s.title)) for id, s in sections.items()}
    texts = {id: Counter(words(s.text)) for id, s in sections.items()}
    rarity = {w: log(1 + len(sections) / (1 + sum(w in t for t in texts.values()))) for w in asked}

    def score(id: str) -> float:
        # Weights chosen on the questions in test_kb.py: matching a word at all counts most, then being in the title.
        return sum(
            rarity[w] * (2 * (w in texts[id] or w in titles[id]) + 1.5 * (w in titles[id]) + log(1 + texts[id][w])) for w in asked
        )

    best = max(sections, key=score)
    matched = {w for w in asked if w in texts[best] or w in titles[best]}
    if len(matched) < 2 and not asked & titles[best]:
        return None
    if sum(rarity[w] for w in matched) < sum(rarity.values()) / 2:  # most of the question is about something else
        return None
    beyond_title = {w: weight for w, weight in rarity.items() if w not in titles[best]}
    return sections[best], _best_lines(sections[best].text, beyond_title)


def _best_lines(text: str, weights: dict[str, float]) -> str:
    """The run of whole lines, up to EXCERPT_CHARS, holding most of the weighted words. The earliest wins a tie."""
    lines = text.split("\n")
    best, chosen = -1.0, (0, len(lines))
    for start in range(len(lines)):
        end, size = start, 0
        while end < len(lines) and (end == start or size + len(lines[end]) + 1 <= EXCERPT_CHARS):
            size, end = size + len(lines[end]) + 1, end + 1
        found = set(words("\n".join(lines[start:end])))
        value = sum(weight for w, weight in weights.items() if w in found)
        if value > best:
            best, chosen = value, (start, end)
    start, end = chosen
    excerpt = "\n".join(lines[start:end])[:EXCERPT_CHARS]
    return ("…\n" if start else "") + excerpt + ("\n…" if end < len(lines) else "")
