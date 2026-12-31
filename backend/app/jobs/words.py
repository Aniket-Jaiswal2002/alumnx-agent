"""Compares skill names that are written in different ways."""
import re

SAME = {
    "genai": "generative ai", "ml": "machine learning", "postgres": "postgresql", "k8s": "kubernetes", "golang": "go", "llm": "llms",
    "js": "javascript", "ts": "typescript", "python3": "python", "html5": "html", "css3": "css", "asp.net": "asp net",
}
PHRASES = {"large language models": "llms", "large language model": "llms", "gen ai": "generative ai"}


def plain(text: str) -> str:
    """One spelling for a skill: ReactJS and React.js are react, LLM APIs is llms api."""
    words = [w.strip(".&") for w in re.findall(r"[a-z0-9+#.&]+", text.lower())]
    words = [SAME.get(w) or re.sub(r"(?<=\w{2})\.?js$", "", w) for w in words]
    text = " ".join(words)
    for long, short in PHRASES.items():
        text = re.sub(rf"\b{long}\b", short, text)
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in text.split())


def mentions(text: str, skill: str) -> bool:
    return bool(plain(skill)) and f" {plain(skill)} " in f" {plain(text)} "


def false_claims(why: str, title: str, skills, proven: str) -> list[str]:
    """Skills a reason gives the person that are not in the resume. Naming the job itself is not a claim."""
    for name in (title, re.split(r" [-–(]|\(|,", title)[0]):
        why = re.sub(re.escape(name.strip()), " ", why, flags=re.I) if name.strip() else why
    return [s for s in skills if mentions(why, s) and not mentions(proven, s)]
