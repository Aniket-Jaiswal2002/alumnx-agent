"""Finds the figures in a text (prices, dates, times, percentages, numbers) and drops claims whose figures no quote holds."""
import re
from collections.abc import Iterable
from decimal import Decimal
from typing import NamedTuple

from .privacy import ALUMNX_OWN

MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
DAY, TO = r"(?<![\d.,:])(\d{1,2})(?:st|nd|rd|th)?", r"\s*(?:-|to|and|se|until|till)\s*"
WORDS = {w: n for n, w in enumerate("two three four five six seven eight nine ten eleven twelve".split(), 2)} | {
    "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "hundred": 100}
WORD = re.compile(rf"\b({'|'.join(WORDS)})\b", re.I)
UNIT = re.compile(r"[\s-]+(?:\w+[\s-]+)?(?:hours?|days?|weeks?|months?|years?|people|persons?|leaders?|seats?|sessions?|projects?)\b", re.I)
NUMBER = r"\d(?:[\d,]*\d)?(?:\.\d+)?"
TIMES = {"k": 1000, "lakh": 100_000, "lakhs": 100_000, "crore": 10_000_000}
MANY = r"(?:\s*(k|lakhs?|crore)\b)?"
PRICE = re.compile(rf"(?:₹|\brs\.?|\binr\b)\s*({NUMBER}){MANY}|(?<![\d,.])({NUMBER}){MANY}\s*(?:rupees|rupaye|rs)\b", re.I)
PERCENT = re.compile(rf"(?<![\d,.])({NUMBER})\s*(?:%|per\s?cent\b)", re.I)
CLOCK = r"(?<![\d.,:])(\d{1,2})(?::(\d\d))?"
HOURS = re.compile(rf"{CLOCK}\s*([ap]m)?{TO}{CLOCK}\s*([ap]m)\b", re.I)
HOUR = re.compile(rf"{CLOCK}\s*([ap]m)\b", re.I)
DATE = re.compile(rf"{DAY}\s*(?:of\s+)?({MONTH})|\b({MONTH})\s*(\d{{1,2}})(?:st|nd|rd|th)?(?![\d:])(?!\s*[ap]m\b)", re.I)


class Fact(NamedTuple):
    kind: str  # price, percent, time, date, month or number
    value: object
    said: str = ""


def _value(number: str, many: str | None = None) -> Decimal:
    return Decimal(number.replace(",", "")) * TIMES.get((many or "").lower(), 1)


def _month(name: str) -> int:
    return MONTHS.index(name[:3].lower()) + 1


def facts(text: str) -> list[Fact]:
    """Every figure in the text. Alumnx's own phone number is left out: it is fixed in the code, not a claim."""
    text = ALUMNX_OWN.sub(" ", text.translate(str.maketrans("–—−‑", "----")))
    text = re.sub(r"\b([ap])\.m\b\.?", r"\1m", text, flags=re.I)
    text = re.sub(r"(?m)^\s*\d{1,2}[.)]\s+", "", text)  # the numbers of a numbered list
    # "3 to 5 January" and "Jan 18-22" are two dates each
    text = re.sub(rf"{DAY}{TO}(\d{{1,2}})(?:st|nd|rd|th)?\s+({MONTH})", r"\1 \3 - \2 \3", text, flags=re.I)
    text = re.sub(rf"\b({MONTH})\s*(\d{{1,2}}){TO}(\d{{1,2}})(?![\d:])(?!\s*(?:{MONTH}|[ap]m\b))", r"\1 \2 - \1 \3", text, flags=re.I)
    found: list[Fact] = []

    def take(pattern: re.Pattern, make) -> None:
        nonlocal text

        def replace(m: re.Match) -> str:
            found.extend(Fact(kind, value, " ".join(m[0].split())) for kind, value in make(m))
            return " ; "
        text = pattern.sub(replace, text)

    def clock(hour: str, minute: str | None, half: str) -> tuple:
        return "time", (int(hour), int(minute or 0), half.lower())

    take(PRICE, lambda m: [("price", _value(m[1] or m[3], m[2] or m[4]))])
    take(PERCENT, lambda m: [("percent", _value(m[1]))])
    take(HOURS, lambda m: [clock(m[1], m[2], m[3] or m[6]), clock(m[4], m[5], m[6])])
    take(HOUR, lambda m: [clock(m[1], m[2], m[3])])
    take(DATE, lambda m: [("date", (int(m[1] or m[4]), _month(m[2] or m[3])))])
    for m in re.finditer(rf"\b({MONTH})", text, re.I):  # a month alone. "may" and "march" are also everyday words
        if m[0][0].isupper() and (m[0] != "May" or re.match(r",?\s*\d{4}", text[m.end():])):
            found.append(Fact("month", _month(m[0]), m[0]))
    found += [Fact("number", _value(m[0]), m[0]) for m in re.finditer(rf"(?<![A-Za-z\d.,]){NUMBER}", text)]
    for m in WORD.finditer(text):  # "two plans" only counts what follows, "two months" is a claim
        if m[0].lower() != "two" or UNIT.match(text[m.end():]):
            found.append(Fact("number", Decimal(WORDS[m[0].lower()]), m[0]))
    return found


def holds(quote: str, fact: Fact) -> bool:
    """A price must be quoted as a price and a date as a date. Any other number only has to be there, whole."""
    there = facts(quote)
    if fact.kind == "month":
        return any(f.value == fact.value if f.kind == "month" else f.kind == "date" and f.value[1] == fact.value for f in there)
    if fact.kind == "number":
        plain = {_value(n) for n in re.findall(rf"(?<![A-Za-z\d.,]){NUMBER}", quote)} | {Decimal(WORDS[w.lower()]) for w in WORD.findall(quote)}
        return fact.value in plain
    return any((f.kind, f.value) == (fact.kind, fact.value) for f in there)


def unquoted(text: str, quotes: Iterable[str]) -> list[Fact]:
    quotes = list(quotes)
    return [f for f in facts(text) if not any(holds(q, f) for q in quotes)]


# "incl. GST" is not the end of a sentence
END = re.compile(r"(?<=[.!?।])(?<!\bincl\.)(?<!\bapprox\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bvs\.)(?<!\bRs\.)(?<!\bno\.)(?<!\bNo\.)\s+(?=\S)")
LEANS = re.compile(r"(it|its|this|that|they|these|those|he|she|both|which|here)\b", re.I)
ASKS_FIGURE = re.compile(r"\b(how (much|many|long|old)|cost|price|fees?|charges?|when|dates?|what time|timings?|kitn\w+|kab)\b", re.I)


class Kept(NamedTuple):
    text: str
    dropped: list[str]  # sentences taken out
    missing: list[str]  # the figures no quote holds, as they were written


def keep_quoted(answer: str, quotes: list[str], question: str, gap: re.Pattern) -> Kept:
    """The answer without the sentences whose figures no quote holds. text is empty if the rest would not answer the question.

    gap finds "the knowledge base doesn't mention". What follows it may repeat a figure from the question: that is no claim.
    """
    asked = {(f.kind, f.value) for f in facts(question)}
    lines, dropped, missing, lost_gap = [], [], [], False
    for line in answer.split("\n"):
        kept, after_drop = [], False
        for sentence in END.split(line):
            admits = gap.search(sentence.replace("’", "'"))
            echoed = {(f.kind, f.value) for f in facts(sentence[admits.end():])} & asked if admits else set()
            bad = [f.said for f in unquoted(sentence, quotes) if (f.kind, f.value) not in echoed]
            if bad or (after_drop and LEANS.match(sentence)):  # "It also ..." means nothing without the sentence before it
                dropped.append(sentence.strip())
                missing += bad
                lost_gap, after_drop = lost_gap or bool(admits), True
            else:
                kept.append(sentence)
                after_drop = False
        if kept or not line.strip():
            lines.append(" ".join(kept))
    if not dropped:
        return Kept(answer, [], [])
    lines = [s for i, s in enumerate(lines) if not s.rstrip().endswith(":") or any(n.strip() for n in lines[i + 1:])]  # an intro to nothing
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if lost_gap or (ASKS_FIGURE.search(question) and not facts(text)):
        text = ""
    return Kept(text, dropped, list(dict.fromkeys(missing)))
