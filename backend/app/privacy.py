"""Strips contact details from everything a user types or uploads, before any model sees it.

The organisers log and can read all traffic on the Gemini key. This finds emails, phone numbers, links and postal
addresses written in the usual ways. It can't recognise every one, and it doesn't look for names.
"""
import re

ALUMNX_OWN = re.compile(
    r"[\w.+-]{1,64}@alumnx\.com|(\+?91[\s-]*)?99490[\s-]*14298|(https?://)?(www\.)?alumnx\.com(/[\w/-]*)?|linkedin\.com/in/vijenderp", re.I,
)
DASH = r"\-\u2010-\u2015\u2212"
JOB_WORD = r"(?:engineer|developer|intern|analyst|scientist|manager|lead|head|consultant|designer|architect|trainee|associate|executive|officer|director|founder|working|worked|work|employed|jobs?|roles?)"
MAIL = r"(?:gmail|googlemail|yahoo|ymail|outlook|hotmail|live|icloud|proton(?:mail)?|rediffmail|zoho|aol)"
AT, DOT = r"(?:@|[(\[{]\s?at\s?[)\]}])", r"(?:\.|[(\[{]\s?dot\s?[)\]}]|\sdot\s)"
# Lengths are limited so that a huge unbroken text can't make the search slow.
CONTACT = re.compile(
    r"https?://\S+|\bwww\.\S+"
    r"|(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{2,63}){1,4}"  # an email address
    # "asha @ gmail.com", "asha(at)gmail.com" and "asha at gmail dot com", but not "Engineer @ Booking.com"
    rf"|(?<![\w.+-])(?!{JOB_WORD}\s)[\w.+-]{{1,64}}\s{{0,2}}{AT}\s{{0,2}}[\w-]{{1,63}}(?:\s{{0,2}}{DOT}\s{{0,2}}[\w-]{{2,63}}){{1,4}}"
    rf"|(?<![\w.+-])[\w.+-]{{1,64}}\sat\s(?:{MAIL}\s{{0,2}}{DOT}|[\w-]{{1,63}}\sdot\s)\s{{0,2}}[\w-]{{2,63}}"
    rf"|(?<!\d)\(?(?:\+?\d(?:[^\S\n]|[().{DASH}/_*\u200b-\u200d\u2060]){{0,3}}){{10,}}"  # a phone number: ten digits or more
    # Split by a comma, a divider or a new line. Only in a phone number's own groups, so that prices and years stay.
    r"|(?<![\d,])(?:\+?91\W{0,3})?[6-9]\d{4}[\s,;|•·_*.]{1,6}\d{5}(?![\d,]\d)"
    r"|(?<![\d,])(?:\+?91\W{0,3})?[6-9]\d{2}[\s,;|•·]{1,4}\d{3}[\s,;|•·]{1,4}\d{4}(?!\d)"
    r"|\b(?:linkedin\.com/in|github\.com)/[\w-]+", re.I,
)
YEAR = re.compile(r"(?<!\d)(19|20)\d\d(?!\d)")

REST = r"[^\n|•]{0,160}"  # an address runs to the end of its line, or to the next divider
STREET = r"(?:Street|Road|Nagar|Colony|Lane|Avenue|Layout|Marg|Society|Apartments|Enclave|Vihar|Residency)"
ADDRESS = re.compile(
    rf"(?i:\b(?:(?:current|permanent|home|postal|residential)\s+)?address\s*[:\-–]){REST}"
    rf"|(?i:\bpin(?:\s?code)?\s*[:\-–]?\s*)\d{{3}}\s?\d{{3}}\b"
    rf"|(?i:\b(?:flat|house|plot|door|apartment|apt|h\.?\s?no|d\.?\s?no)\b\.?\s*(?:no\b\.?)?\s*[:#-]?\s*)\d{REST}"
    rf"|(?<![\w.])\d{{1,5}}[\w/-]{{0,8}},?\s+(?:[A-Z][\w']{{0,30}}\s+){{1,4}}{STREET}\b(?=\s*(?:[,|•\n]|$)|\s+(?:No|\d)){REST}"
    # A line that ends in a PIN code: "Pune, Maharashtra - 411 001, India"
    rf"|(?<![^\n|•])[^\n|•\d]{{2,80}}(?:[-–,]\s*|(?i:telangana|karnataka|maharashtra|pradesh|nadu|delhi|kerala|gujarat|bengal|punjab|haryana|rajasthan)\s+)[1-9]\d{{2}}\s?\d{{3}}(?!\d)(?:,?\s*India)?"
)


def _is_dates(match: str) -> bool:
    """12/05/2019 - 14/06/2021 has as many digits as a phone number, but only years are longer than two digits."""
    if not re.fullmatch(r"[\d\s().\-–—/+]+", match) or not YEAR.search(match):
        return False
    return sum(len(n) for n in re.findall(r"\d{3,}", YEAR.sub(" ", match))) <= 3


def _contacts(text: str) -> str:
    def strip(m: re.Match) -> str:
        own = ALUMNX_OWN.match(m[0])
        return m[0] if _is_dates(m[0]) or (own and not re.search(r"\w", m[0][own.end():])) else "[contact] "
    return CONTACT.sub(strip, text)


def redact(text: str) -> str:
    return ADDRESS.sub("[address] ", _contacts(text))


def clean(messages: list[dict]) -> list[dict]:
    """What may be sent to a model. The system prompt is ours, and our replies quote Alumnx's own office address."""
    strip = {"user": redact, "assistant": _contacts}
    return [m | {"content": strip[m["role"]](m["content"])} if m["role"] in strip else m for m in messages]
