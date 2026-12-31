"""Decides what may go to the organiser's Gemini key, whose traffic is logged and read by the organisers."""
import re

# Only these steps may use that key. Anything else, such as reading a resume or ranking jobs for one, never can.
SHARED_STAGES = frozenset({"classify", "embed", "answer", "sentiment"})
LONG_MESSAGE = 600  # a pasted resume is long. Questions are not

ALUMNX_CONTACTS = re.compile(r"[\w.+-]+@alumnx\.com|(\+?91[\s-]*)?99490[\s-]*14298|linkedin\.com/in/vijenderp\b", re.I)
CONTACT = re.compile(
    r"[\w.+-]+@[\w-]+\.\w+"  # an email address
    r"|(?<!\d)(?:\+?\d[\s().-]{0,2}){10,}"  # a phone number: ten digits or more
    r"|\b(?:linkedin\.com/in|github\.com)/[\w-]+", re.I,
)


def looks_personal(text: str) -> bool:
    return len(text) > LONG_MESSAGE or has_contact(text)


def has_contact(text: str) -> bool:
    return CONTACT.search(ALUMNX_CONTACTS.sub(" ", text)) is not None


def may_share(stage: str, messages: list[dict]) -> bool:
    """Our own replies can be long, so only the user's messages are judged by length. The rules and chunks are ours."""
    return stage in SHARED_STAGES and not any(
        looks_personal(m["content"]) if m["role"] == "user" else has_contact(m["content"])
        for m in messages if m["role"] != "system"
    )
