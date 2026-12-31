"""Decides what may go to the organiser's Gemini key, whose traffic is logged and read by the organisers.

Resume uploads can never reach it: their steps are not in SHARED_STAGES. For typed chat this file can only recognise
signs of personal text, so it leans towards "personal": a wrong guess only means that our own key answers.
"""
import re

# Only these steps may use that key. Anything else, such as reading a resume or ranking jobs for one, never can.
SHARED_STAGES = frozenset({"classify", "embed", "answer", "sentiment"})
LONG_MESSAGE = 400  # a pasted resume is long. Questions are not

ALUMNX_CONTACTS = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@alumnx\.com|(\+?91[\s-]*)?99490[\s-]*14298|linkedin\.com/in/vijenderp\b", re.I)
# Lengths are limited so that a huge unbroken text can't make the search slow.
CONTACT = re.compile(
    r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}\.\w{2,}"  # an email address
    r"|(?<!\d)\(?(?:\+?\d[\s().\-–—/]{0,3}){10,}"  # a phone number: ten digits or more
    r"|\b(?:linkedin\.com/in|github\.com)/[\w-]+", re.I,
)
ABOUT_ME = re.compile(
    r"\b(my name is|my (resume|cv|profile|skills|background)|(resume|cv) (of|for)|curriculum vitae"
    r"|i(’|')?(m| am) (a|an|currently|working)\b|i (have |’ve |'ve )?(work(ed)?|built|led) (at|as|for|in|with|on)\b"
    r"|i(’|'| ha)ve (over |about |around )?\d+\+? ?(years|yrs|months)|\d+\+? ?(years|yrs)(’|')? (of )?(\w+ )?experience"
    r"|b\.? ?tech|m\.? ?tech|b\.sc|m\.sc|b\.e\.|bca|mca)\b"
    r"|\b(skills|work experience|experience|education|projects|employment)\s*:"
    r"|\b(19|20)\d\d\s*(-|–|—|to)\s*((19|20)\d\d|present|now|today|current)\b", re.I,
)
YEAR = re.compile(r"(?<!\d)(19|20)\d\d(?!\d)")


def _is_dates(match: str) -> bool:
    """12/05/2019 - 14/06/2021 has as many digits as a phone number, but only years are longer than two digits."""
    if not re.fullmatch(r"[\d\s().\-–—/+]+", match) or not YEAR.search(match):
        return False
    return sum(len(n) for n in re.findall(r"\d{3,}", YEAR.sub(" ", match))) <= 3


def has_contact(text: str) -> bool:
    return any(not _is_dates(m[0]) for m in CONTACT.finditer(ALUMNX_CONTACTS.sub(" ", text)))


def looks_personal(text: str) -> bool:
    return len(text) > LONG_MESSAGE or has_contact(text) or ABOUT_ME.search(text) is not None


def redact(text: str) -> str:
    """Remove contact details, before a resume reaches any model."""
    text = re.sub(r"https?://\S+", "[link]", text)
    return CONTACT.sub(lambda m: m[0] if _is_dates(m[0]) else "[contact] ", text)


def may_share(stage: str, messages: list[dict]) -> bool:
    """Our own replies can be long, so only the user's messages are judged by length. The rules and chunks are ours."""
    return stage in SHARED_STAGES and not any(
        looks_personal(m["content"]) if m["role"] == "user" else has_contact(m["content"])
        for m in messages if m["role"] != "system"
    )
