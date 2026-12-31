"""Works out what a job request asks for. In code, so the same words always give the same search."""
import re
from dataclasses import asdict, dataclass

# The board writes both spellings, and a search for one doesn't find the other.
PLACES = {
    "Gurugram": ("Gurgaon",), "Bengaluru": ("Bangalore", "Banglore"), "Mumbai": ("Bombay",), "Chennai": ("Madras",), "Delhi": ("New Delhi",),
    "Kolkata": ("Calcutta",), "Hyderabad": (), "Pune": (), "Noida": (), "Ahmedabad": (), "Jaipur": (), "Kochi": ("Cochin",), "Indore": (),
    "Chandigarh": (), "Mohali": (), "Coimbatore": (), "Thiruvananthapuram": ("Trivandrum",), "Visakhapatnam": ("Vizag",), "Vijayawada": (),
    "Lucknow": (), "Bhubaneswar": (), "Nagpur": (), "Surat": (), "Vadodara": (), "Mysuru": ("Mysore",), "Bhopal": (), "Goa": (), "India": (),
    "San Francisco": (), "New York": (), "London": (), "Singapore": (), "Dubai": (), "United States": (), "United Kingdom": (), "Canada": (), "Germany": (),
}
REGIONS = {"NCR": ("Delhi", "Gurugram", "Noida")}
MODES = {"remote": r"remote(ly)?|work from home|wfh", "hybrid": r"hybrid", "office": r"on-?site|in-?office|office"}

PLAIN_REQUEST = re.compile(
    r"\b(a|also|an|and|any|are|around|at|based|can|could|do|find|fit|fits|for|from|get|give|have|i|in|is|it|job|jobs|just|like|list|located|location|looking"
    r"|match|matching|matches|me|more|my|near|now|of|ok(ay)?|on|only|ones?|openings?|opportunit(y|ies)|or|please|positions?|profile|resume|cv|roles?|search|show|skills?|some|suggest|suit"
    r"|that|the|them|there|these|those|this|to|vacanc(y|ies)|want|what about|which|with|work|you|your|cit(y|ies))\b", re.I,
)
ABOUT_RESUME = re.compile(r"\b(resume|cv|profile|my skills?|suits? me|fits? me|for me)\b", re.I)
NARROWS = re.compile(r"\b(only|just|ones?|those|these|instead|which of)\b", re.I)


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
    mode = ""
    for name, pattern in MODES.items():
        text, n = re.subn(rf"\b({pattern})\b", " ", text, flags=re.I)
        mode = mode or (name if n else "")
    return text, tuple(dict.fromkeys(places)), mode


def names_work(text: str) -> bool:
    """Whether a job request says what to look for, or is only "jobs for me" or a place."""
    return bool(re.search(r"\w", PLAIN_REQUEST.sub(" ", _take(text)[0])))


def understand(text: str, query: str, narrows: bool, last: Ask) -> Ask:
    """query and narrows are the model's reading. They only matter when the text itself names something besides a place."""
    _, places, mode = _take(text)
    if names_work(text) and not (narrows and NARROWS.search(text)):
        topic = " ".join(_take(query)[0].split())
        topic = re.sub(r"^(jobs?|roles?|openings?) (in|at|for|as) |( (jobs?|roles?|openings?))?( (in|at|near|for))?$", "", topic, flags=re.I).strip(" ,.?!")
        return Ask(topic or " ".join(PLAIN_REQUEST.sub(" ", _take(text)[0]).split())[:100], places, mode)
    if ABOUT_RESUME.search(text):
        return Ask("", places, mode)
    if mode == "remote" and not places:
        return Ask(last.topic, (), mode)  # remote work is in no city
    return Ask(last.topic, places or last.places, mode or ("" if places and last.mode == "remote" else last.mode))
