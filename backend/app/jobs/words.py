"""Compares skill names that are written in different ways."""
import re
from functools import cached_property, lru_cache

SAME = {
    "genai": "generative ai", "ml": "machine learning", "postgres": "postgresql", "k8s": "kubernetes", "golang": "go", "llm": "llms",
    "js": "javascript", "ts": "typescript", "python3": "python", "html5": "html", "css3": "css", "asp.net": "asp net",
    "evals": "evaluation", "evaluations": "evaluation", "cicd": "ci cd", "powerbi": "power bi", "restful": "rest", "sklearn": "scikit learn", "finetuning": "fine tuning",
}
PHRASES = {
    "large language models": "llms", "large language model": "llms", "gen ai": "generative ai", "model context protocol": "mcp",
    "retrieval augmented generation": "rag", "vector dbs?": "vector database", "vector stores?": "vector database",
    "amazon web services?": "aws", "google cloud platform": "gcp", "google cloud": "gcp", "microsoft azure": "azure", "natural language processing": "nlp", "llms operations?": "llmops",
}
# Knowing the first means having the second. Used for matches and gaps, never for what a reason may claim.
MEANS = {
    **dict.fromkeys(("FAISS", "Pinecone", "pgvector", "Chroma", "ChromaDB", "Weaviate", "Qdrant", "Milvus"), ("Vector Databases",)),
    **dict.fromkeys(("LangGraph", "CrewAI", "AutoGen", "Google ADK", "Agentic AI", "AI Agents", "Multi-Agent Systems", "Agentic Workflows"), ("AI Agents", "Agentic AI", "Agentic Workflows")),
    **dict.fromkeys(("OpenAI API", "Gemini API", "Claude API", "LLM APIs"), ("LLM APIs", "LLMs", "Generative AI")),
    **dict.fromkeys(("RAG", "LangChain", "LlamaIndex"), ("LLMs", "Generative AI")), "LLMs": ("Generative AI",), "Prompt Engineering": ("Generative AI",), "LoRA": ("Fine-tuning",), "Next.js": ("React",), "GitHub Actions": ("CI/CD",), "Jenkins": ("CI/CD",),
    "PostgreSQL": ("SQL",), "MySQL": ("SQL",), "PySpark": ("Apache Spark", "Spark", "Python"), "Apache Spark": ("Spark",),
}
# Looked for in every resume, so a long resume can't lose them. No everyday words such as "excel" or "go".
KNOWN = (
    "Python", "SQL", "Java", "JavaScript", "TypeScript", "C++", "React", "Next.js", "Node.js", "FastAPI", "Flask", "Django", "Spring Boot", "REST APIs", "GraphQL",
    "PostgreSQL", "MySQL", "MongoDB", "Redis", "Kafka", "Docker", "Kubernetes", "Jenkins", "Git", "Linux", "Ansible", "Selenium", "AWS", "Azure", "GCP", "CI/CD", "GitHub Actions", "Terraform",
    "Machine Learning", "Deep Learning", "NLP", "Computer Vision", "PyTorch", "TensorFlow", "Keras", "scikit-learn", "Pandas", "NumPy", "OpenCV",
    "Generative AI", "LLMs", "LLM APIs", "OpenAI API", "Gemini API", "Claude API", "RAG", "LangChain", "LangGraph", "LlamaIndex", "CrewAI", "AutoGen", "Google ADK",
    "MCP", "AI Agents", "Agentic AI", "Agentic Workflows", "Multi-Agent Systems", "Prompt Engineering", "Fine-tuning", "LoRA", "Hugging Face", "MLOps", "LLMOps",
    "Agent Evaluation", "LLM Evaluation", "Model Evaluation", "Guardrails", "Observability", "LangSmith", "Langfuse", "OpenTelemetry", "LiteLLM",
    "Vector Databases", "Embeddings", "FAISS", "Pinecone", "pgvector", "Chroma", "ChromaDB", "Weaviate", "Qdrant", "Milvus",
    "System Design", "Microservices", "Data Engineering", "Data Pipelines", "PySpark", "Apache Spark", "Airflow", "Power BI", "Tableau", "n8n", "Streamlit", "Gradio",
)
VAGUE = frozenset("a an and in of or the to using with ability basic experience expertise framework fundamental hands knowledge on practice proficiency skill strong technique tool understanding algorithm application concept library pipeline server service system".split())
# Skills that are also everyday words or other short forms. A resume has to spell them like the skill.
SPELLED = {
    "React": r"\bReact(\.?[jJ][sS]| Native)?\b", "Next.js": r"(?i:\bnext\.?js\b)", "Node.js": r"(?i:\bnode\.?js\b)", "Airflow": r"\bAirflow\b", "Chroma": r"\bChroma\b",
    "MCP": r"(?i:model context protocol)|^(?![\s\S]*Certified Professional)[\s\S]*\bMCP\b", "Git": r"\bGit\b", "Embeddings": r"(?i:\bembeddings?\b)",
}


class Text(str):
    """A long text that is checked for many skills. Its plain form is worked out once and goes away with it."""

    @cached_property
    def plain(self) -> str:
        return _plain(str(self))


def plain(text: str) -> str:
    """One spelling for a skill: ReactJS and React.js are react, LLM APIs is llms api."""
    if isinstance(text, Text):
        return text.plain
    return _short(text) if len(text) <= 80 else _plain(text)  # never cache a long text: it can be a resume


@lru_cache(maxsize=4096)
def _short(text: str) -> str:
    return _plain(text)


def _plain(text: str) -> str:
    words = [w.strip(".&") for w in re.findall(r"[a-z0-9+#.&]+", text.lower())]
    words = [SAME.get(w) or re.sub(r"(?<=\w{2})\.?js$", "", w) for w in words]
    text = " ".join(words)
    for long, short in PHRASES.items():
        text = re.sub(rf"\b{long}\b", short, text)
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in text.split())


def mentions(text: str, skill: str) -> bool:
    return bool(plain(skill)) and f" {plain(skill)} " in f" {plain(text)} "


# Too broad to be missing. "Gap: AI" tells nobody anything.
BROAD = VAGUE | frozenset("ai engineering software programming coding problem solving analytical thinking communication written technical operation automation workflow".split())


CLAIMS = frozenset(KNOWN) - {"Generative AI", "Agentic AI", "AI Agents", "Agentic Workflows", "LLMs", "Git", "Linux"}  # those also describe a job, so only if one lists them


def in_text(text: str, skill: str) -> bool:
    """mentions, for whole sentences, where "next" is not Next.js."""
    exact = next((p for name, p in SPELLED.items() if plain(name) == plain(skill)), None)
    return bool(re.search(exact, text)) if exact else mentions(text, skill)


def parts(skill: str) -> list[str]:
    """"JavaScript / TypeScript" is met by either one."""
    one_name = re.fullmatch(r"(ci/cd|ui/ux|tcp/ip|a/b.*|pl/sql)", skill.strip(), re.I)
    return [skill] if one_name else [skill, *(p for p in re.split(r"\s*/\s*|\s+or\s+", skill) if p.strip() and p != skill)]


def has_skill(evidence: str, skill: str) -> bool:
    """Whether the resume shows this skill, under any of its names. FAISS is a vector database."""
    return any(mentions(evidence, p) or any(mentions(evidence, name) for name, others in MEANS.items() if plain(p) in map(plain, others)) for p in parts(skill))


def shown_in(text: str, skill: str) -> bool:
    """has_skill for the file itself, where "the next quarter" is not Next.js."""
    names = (*parts(skill), *(name for name, others in MEANS.items() if {plain(p) for p in parts(skill)} & {plain(o) for o in others}))
    return any(in_text(text, n) if len(n) > 2 else n.isupper() and bool(re.search(rf"\b{n}\b", text)) for n in names)


def lacks_skill(evidence: str, skill: str) -> bool:
    """Stricter than not has_skill: "LLM evaluation" is no gap for someone with "agent evaluation" and "LLMs"."""
    words = [w for w in plain(skill).split() if w not in VAGUE]
    words = words if words != ["data"] else plain(skill).split()  # "data" alone proves nothing
    return not BROAD.issuperset(words) and not has_skill(evidence, skill) and not set(words) <= set(plain(evidence).split())


def false_claims(why: str, title: str, skills, proven: str) -> list[str]:
    """Skills a reason gives the person that are not in the resume. Naming the job itself is not a claim."""
    every = {*skills, *CLAIMS}
    first = re.split(r" [-–(]|\(|,", title)[0]
    for name in (title, *([] if any(plain(first) == plain(s) for s in every) else [first])):  # "Java (Spring Boot) Developer" begins with a skill
        why = re.sub(re.escape(name.strip()), " ", why, flags=re.I) if name.strip() else why
    why = Text(why)
    return [s for s in every if in_text(why, s) and not mentions(proven, s)]
