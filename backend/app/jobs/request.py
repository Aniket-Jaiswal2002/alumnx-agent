"""Works out what a job request asks for. In code, so the same words always give the same search."""
import re
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher

from .words import KNOWN, mentions, plain

# The board writes both spellings, and a search for one doesn't find the other.
PLACES = {
    "Gurugram": ("Gurgaon",), "Bengaluru": ("Bangalore", "Banglore"), "Mumbai": ("Bombay",), "Chennai": ("Madras",), "Delhi": ("New Delhi",),
    "Kolkata": ("Calcutta",), "Hyderabad": (), "Pune": (), "Noida": (), "Ahmedabad": (), "Jaipur": (), "Kochi": ("Cochin",), "Indore": (),
    "Chandigarh": (), "Mohali": (), "Coimbatore": (), "Thiruvananthapuram": ("Trivandrum",), "Visakhapatnam": ("Vizag",), "Vijayawada": (),
    "Lucknow": (), "Bhubaneswar": (), "Nagpur": (), "Surat": (), "Vadodara": (), "Mysuru": ("Mysore",), "Bhopal": (), "Goa": (), "India": (),
    "San Francisco": (), "New York": (), "London": (), "Singapore": (), "Dubai": (), "United States": ("USA", "America"), "United Kingdom": (), "Canada": (), "Germany": (),
    "Nashik": (), "Thane": (), "Aurangabad": (), "Patna": (), "Ranchi": (), "Raipur": (), "Kanpur": (), "Agra": (), "Varanasi": (), "Dehradun": (), "Guwahati": (),
    "Mangaluru": ("Mangalore",), "Madurai": (), "Tiruchirappalli": ("Trichy",), "Warangal": (), "Rajkot": (), "Udaipur": (), "Jodhpur": (), "Ludhiana": (),
    "Faridabad": (), "Ghaziabad": (), "Hubli": (), "Kota": (), "Puducherry": ("Pondicherry",),
}
SHORT = (("United States", re.compile(r"\bU\.?S\.?(?!\w)")), ("United Kingdom", re.compile(r"\bU\.?K\.?(?!\w)", re.I)))  # "us" is a word, "US" is a place
REGIONS = {"NCR": ("Delhi", "Gurugram", "Noida")}
MODES = {"remote": r"remote(ly)?|work from home|wfh", "hybrid": r"hybrid", "office": r"on-?site|in-?office|(?<!microsoft )(?<!ms )(?<!back )(?<!front )office(?! (manager|admin\w*|assistant|executive))"}
NOT_MODE = re.compile(r"\b(not|no|non|without|except)[ -](in[ -])?(remote|work from home|wfh|office)\b", re.I)
NOT_A_CITY = frozenset(("indoor", "indoors", "german"))  # words that look like a misspelt place

# Words that don't say what work they want, in English and in Hinglish.
PLAIN_REQUEST = re.compile(
    r"\b(a|about|according|all|also|am|an|and|any|anything|anywhere|are|around|at|available|based|best|bring|call|can|check|cit(y|ies)|could|do|else|entry|every|experience|find|fit|fits"
    r"|for|freshers?|from|get|give|good|have|hello|help|hey|hi|how|i|in|is|job|jobs|junior|just|kindly|latest|level|like|list|locations?|located|look|looking|match|matching|matches|me|more|most|my"
    r"|near|nearby|need|new|now|of|ok(ay)?|on|only|ones?|openings?|opportunit(y|ies)|or|other|please|positions?|pls|profile|resume|cv|roles?|same|search|see|send|senior|show|similar|skills?|some"
    r"|something|suggest|suit|suitable|suits|thanks?|that|the|them|then|there|these|this|those|to|top|us|vacanc(y|ies)|want|was|what|where|which|with|work|would|you|your"
    r"|aur|bas|batao|bhi|chahiye|de|dekho|dena|dikha|dikhao|do|hai|hain|ka|ke|ki|ko|koi|kuch|kya|liye|main|me|mein|mera|mere|mujhe|naukri|se|sirf|wala|wale|wali)\b", re.I,
)
ABOUT_RESUME = re.compile(r"\b(resume|cv|profile|my (skills?|skillset|experience|background)|(suits?|fits?) me|for me)\b", re.I)
NARROWS = re.compile(r"\b(only|just|ones?|those|these|instead|which of|sirf|bas|wale|wala|wali)\b", re.I)
ANYWHERE = re.compile(r"\b(anywhere|any (place|city|location))\b", re.I)
UNKNOWN_PLACE = re.compile(r"\b(?:in|near|around) (?:the )?([a-z]{4,}(?: [A-Z][a-z]+)?)\b", re.I)
# A kind of company or of contract. The board lists neither, so these can't narrow a search.
COMPANY = re.compile(
    r"\b(startups?|compan\w+|firms?|mncs?|agenc\w+|industr\w+|sectors?|domains?|fields?|organi[sz]ations?|healthcare|health|bank\w*|fintech|edtech|product|services?|retail|education|government|private|public"
    r"|big|small|large|early|stage|full[- ]?time|part[- ]?time|paid|unpaid|contract|permanent|verified|recent|urgent|high[- ]?paying|walk-?ins?|english|hindi|tech|technology|software)\b", re.I,
)
ONLY_JOBS = re.compile(r"\b(?:only|just|sirf|bas)\b(.{1,40}?)\b(?:jobs|roles|positions|openings|vacancies)\b", re.I)  # "only teaching jobs"
ROLE = re.compile(r"\b(engineer\w*|develop\w+|scientist|analyst|analytics|design\w*|architect|manager|consultant|tester|testing|intern|internship|researcher|writer|sales|marketing|finance|hr|devops)\b", re.I)
ALSO_WORK = ("Go", "R", "C", "C#", "Excel", "AI", "Rust", "Scala", "PHP", "Ruby", "Swift", "Kotlin", "Angular", "Vue", "Full Stack", "Frontend", "Backend", "Data")


@dataclass(frozen=True)
class Ask:
    """topic is a role or skill they named. Without one, the search goes by the resume."""

    topic: str = ""
    places: tuple[str, ...] = ()
    mode: str = ""

    def as_dict(self) -> dict:
        return asdict(self) | {"places": list(self.places)}

    @classmethod
    def load(cls, saved: dict | None) -> "Ask":
        return cls(saved["topic"], tuple(saved["places"]), saved["mode"]) if saved else cls()

    def allows(self, location: str, mode: str) -> bool:
        spellings = [s for p in self.places for s in (p, *PLACES.get(p, ()))]
        near = not spellings or any(re.search(rf"\b{re.escape(s)}\b", location, re.I) for s in spellings)
        return near and (not self.mode or self.mode == mode.lower() or (self.mode == "remote" and "remote" in location.lower()))

    def keywords(self) -> list[str]:
        """What to look up on the board to find enough jobs that pass the filter."""
        return [*(s for p in self.places for s in (p, *PLACES.get(p, ())[:1])), *([self.mode] if self.mode else [])]


def _alike(a: str, b: str) -> bool:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.8


def _misspelt(word: str) -> str | None:
    names = ((place, s) for place, others in PLACES.items() for s in (place, *others) if len(s) >= 6 and " " not in s)
    return next((place for place, s in names if word[0].lower() == s[0].lower() and _alike(word, s)), None)


def _take(text: str) -> tuple[str, tuple[str, ...], str]:
    """The text without its places and work mode, then those two."""
    places: list[str] = []
    for region, inside in REGIONS.items():
        text, n = re.subn(rf"\b(delhi )?{region}\b", " ", text, flags=re.I)
        places += inside if n else ()
    for place, others in PLACES.items():
        spellings = "|".join(re.escape(s) for s in sorted((place, *others), key=len, reverse=True))
        text, n = re.subn(rf"\b({spellings})\b", " ", text, flags=re.I)
        places += [place] if n else []
    for place, short in SHORT:
        text, n = short.subn(" ", text)
        places += [place] if n else []
    for word in re.findall(r"[A-Za-z]{5,}", text):  # "Hydrabad", "Gurgoan"
        if not PLAIN_REQUEST.fullmatch(word) and word.lower() not in NOT_A_CITY and (place := _misspelt(word)):
            text, places = text.replace(word, " ", 1), [*places, place]
    mode = ""
    if m := NOT_MODE.search(text):
        text, mode = NOT_MODE.sub(" ", text), "remote" if m[3].lower() == "office" else "office"
    for name, pattern in MODES.items():
        text, n = re.subn(rf"\b({pattern})\b", " ", text, flags=re.I)
        mode = mode or (name if n else "")
    return text, tuple(dict.fromkeys(places)), mode


def _work(text: str) -> list[str]:
    """The words that could name a role or a skill."""
    return re.findall(r"[\w][\w+#.-]*", PLAIN_REQUEST.sub(" ", re.sub(r"\[[^\]]*\]", " ", _take(text)[0])))


def names_work(text: str) -> bool:
    """Whether a job request says what to look for, or is only "jobs for me" or a place."""
    return bool(_work(text))


def is_work(topic: str) -> bool:
    """A role or skill we are sure of, and not a kind of company."""
    return bool(ROLE.search(topic)) or any(mentions(topic, s) for s in (*KNOWN, *ALSO_WORK))


def _topic(text: str, query: str, narrows: bool) -> str:
    """The role or skill this message names. query is the model's reading of it, which may repeat an earlier search."""
    said, meant = _work(text), _work(query)
    if not said:
        return ""
    if meant and query.strip() != text.strip()[:100]:
        spoken, wanted = plain(" ".join(said)).split(), plain(" ".join(meant)).split()
        same = any(a == b or (len(a) > 3 and _alike(a, b)) for a in spoken for b in wanted)
        topic = " ".join(re.sub(r"\[[^\]]*\]", " ", _take(query)[0]).split())
        topic = re.sub(r"^((find|show|search|jobs?|roles?|openings?|only) )+((me|in|at|for|as) )*|( (jobs?|roles?|openings?|ones?|for|freshers?|in|at|near))+$", "", topic, flags=re.I).strip(" ,.?!")
        return topic if same or not (narrows or ABOUT_RESUME.search(text)) else ""
    return "" if narrows or ABOUT_RESUME.search(text) or len(said) > 4 else " ".join(said)


def understand(text: str, query: str, narrows: bool, last: Ask) -> Ask:
    """query and narrows are the model's reading. What the text itself says comes first."""
    _, places, mode = _take(text)
    cue = bool(NARROWS.search(text))
    if not places and cue and (m := UNKNOWN_PLACE.search(_take(text)[0])) and _work(m[1]) and not is_work(m[1]) and not COMPANY.search(m[1]):
        places, text = (m[1].title(),), text.replace(m[1], " ")
    topic = _topic(text, query, narrows)
    named = (m := ONLY_JOBS.search(text)) and _work(m[1]) and not COMPANY.search(m[1])
    if topic and (not cue or named or is_work(topic)):
        return Ask(topic, places or (last.places if cue else ()), mode or (last.mode if cue else ""))
    if ABOUT_RESUME.search(text):
        return Ask("", places, mode)
    if ANYWHERE.search(text) or (mode == "remote" and not places):  # remote work is in no city
        return Ask(last.topic, (), mode)
    return Ask(last.topic, places or last.places, mode or ("" if places and last.mode == "remote" else last.mode))
