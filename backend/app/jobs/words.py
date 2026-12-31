"""Compares skill names that are written in different ways."""
import re

SAME = {"genai": "generative ai", "ml": "machine learning", "postgres": "postgresql", "k8s": "kubernetes", "golang": "go", "llm": "llms"}


def plain(text: str) -> str:
    """One spelling for a skill: ReactJS and React.js are react, LLM APIs is llms api."""
    words = [re.sub(r"(?<=\w{2})\.?js$", "", w) for w in re.findall(r"[a-z0-9+#.]+", text.lower())]
    words = [SAME.get(w.strip("."), w.strip(".")) for w in words]
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in " ".join(words).split())


def mentions(text: str, skill: str) -> bool:
    return bool(plain(skill)) and f" {plain(skill)} " in f" {plain(text)} "
