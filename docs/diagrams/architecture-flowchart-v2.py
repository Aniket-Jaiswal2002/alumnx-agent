"""Draws submission/architecture-flowchart-v2.png. Run from the project folder: python docs/diagrams/architecture-flowchart-v2.py"""
import subprocess
import tempfile
from html import escape
from pathlib import Path

W, H = 2200, 1215
OUT = Path(__file__).resolve().parents[2] / "submission" / "architecture-flowchart-v2.png"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
STYLE = {"code": ("#ffffff", "#5b6b73"), "model": ("#e1effd", "#1f64a8"), "alumnx": ("#fef0d6", "#a86a0b"), "store": ("#e0f4e6", "#1d7a45")}
out = []


def text(x, y, s, size=20, weight=400, anchor="middle", fill="#33434b"):
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" fill="{fill}">{escape(s)}</text>')


def words(cx, cy, title, lines):
    top = cy - (len(lines) * 26) / 2 + 6
    text(cx, top, title, 22, 600, fill="#12252e")
    for i, line in enumerate(lines, 1):
        text(cx, top + 2 + i * 26, line, 19)


def box(x1, y1, x2, y2, kind, title, *lines):
    fill, edge = STYLE[kind]
    out.append(f'<rect x="{x1}" y="{y1}" width="{x2 - x1}" height="{y2 - y1}" rx="10" fill="{fill}" stroke="{edge}" stroke-width="2.2"/>')
    words((x1 + x2) / 2, (y1 + y2) / 2, title, lines)


def line(*points, head=True):
    d = "M" + " L".join(f"{x} {y}" for x, y in points)
    arrow = ' marker-end="url(#a)"' if head else ""
    out.append(f'<path d="{d}" fill="none" stroke="#44545c" stroke-width="2.4"{arrow}/>')


text(70, 62, "Alumnx AI Labs chat agent: process flow and architecture (v2)", 34, 600, "start", "#12252e")
x = 70
for kind, label, width in (
    ("code", "My code", 130), ("model", "Model call (Gemini; Groq is the backup for text, on my own key)", 620),
    ("alumnx", "Alumnx service", 190), ("store", "Storage", 120),
):
    fill, edge = STYLE[kind]
    out.append(f'<rect x="{x}" y="88" width="28" height="21" rx="5" fill="{fill}" stroke="{edge}" stroke-width="2"/>')
    text(x + 38, 106, label, 19, anchor="start")
    x += width + 30

box(70, 140, 270, 245, "code", "User", "in a browser")
box(340, 140, 620, 245, "code", "WhatsApp-style chat", "React")
box(690, 140, 990, 245, "code", "Backend", "FastAPI, loads chat history")
box(1060, 140, 1460, 245, "model", "Pick the tool", "Gemini 3.1 Flash-Lite, also rewrites", "the question to stand on its own")
for a, b in ((270, 340), (620, 690), (990, 1060)):
    line((a, 192), (b - 3, 192))
line((1460, 192), (1927, 192))
text(1693, 178, "Greeting or off topic: short fixed reply", 19)
line((1260, 245), (1260, 285), (30, 285), (30, 810), (67, 810))
line((30, 405), (67, 405))

text(70, 328, "A. Question about Alumnx: search_knowledge_base", 22, 600, "start", "#12252e")
box(70, 350, 330, 460, "model", "Embed the question", "Gemini Embedding 2")
box(690, 350, 950, 460, "code", "Hybrid search", "vectors + keywords:", "top 4 chunks + openings")
box(1010, 350, 1270, 460, "model", "Write the answer", "Gemini 3.1 Flash-Lite sees", "only the chunks found")
out.append('<path d="M1330 405 L1455 312 L1580 405 L1455 498 Z" fill="#ffffff" stroke="#5b6b73" stroke-width="2.2"/>')
words(1455, 402, "Is its quote", ["really in those", "chunks?"])
box(1650, 355, 1870, 455, "code", "Answer", "with its source section")
box(1650, 520, 1870, 620, "code", "Honest refusal", "“Not in the", "knowledge base”")
line((330, 405), (687, 405))
line((950, 405), (1007, 405))
line((1270, 405), (1327, 405))
line((1580, 405), (1647, 405))
text(1612, 393, "Yes", 19)
line((1455, 498), (1455, 570), (1647, 570))
text(1550, 558, "No", 19)
line((1870, 405), (1927, 405))
line((1870, 570), (1927, 570))

text(70, 538, "Once for each knowledge base version", 19, 600, "start")
box(70, 555, 330, 665, "code", "Split at headings", "long ones at subheadings,", "tables whole, path on top")
box(390, 555, 630, 665, "model", "Embed each chunk", "Gemini Embedding 2")
box(690, 555, 950, 665, "store", "Vector store", "pgvector on Neon Postgres:", "44 chunks")
line((330, 610), (387, 610))
line((630, 610), (687, 610))
line((820, 555), (820, 463))

text(70, 733, "B. Resume or job search: search_jobs_by_resume, search_jobs_by_keyword", 22, 600, "start", "#12252e")
box(70, 750, 380, 870, "code", "Read the resume", "PDF or Word; contact details", "removed, file not kept")
box(440, 750, 700, 870, "model", "Extract profile", "skills, experience,", "qualifications")
box(760, 750, 1090, 870, "alumnx", "Alumnx Jobs over MCP", "search_jobs_by_resume", "search_jobs_by_keyword")
box(1150, 750, 1490, 870, "model", "Re-rank the jobs", "best fit first, with one line", "on why each job matches")
for a, b in ((380, 440), (700, 760), (1090, 1150), (1490, 1930)):
    line((a, 810), (b - 3, 810))
text(925, 898, "Search only: post_job is blocked in code", 19)

box(1930, 140, 2160, 870, "code", "Reply in chat", "an answer with its", "source, or job cards", "with links", "", "The user can tap:", "Happy", "Neutral", "Not happy")
line((2045, 870), (2045, 940), (340, 940), (340, 992))
text(1300, 966, "Saved after every message: chat, feedback, trace, tokens and cost", 19)

box(70, 995, 610, 1105, "store", "Neon Postgres (same database)", "chats, extracted profile, human feedback, AI", "sentiment, and a trace of every message")
box(700, 995, 1050, 1105, "model", "Judge sentiment", "from the conversation, when", "the user gave no feedback")
box(1140, 995, 2160, 1105, "code", "Dashboard", "question types, tokens and cost, the trace of each message, test scores,", "human feedback shown apart from AI sentiment")
line((610, 1050), (697, 1050))
line((1050, 1050), (1137, 1050))
line((340, 1105), (340, 1150), (1650, 1150), (1650, 1108))
text(1000, 1180, "Usage, traces, conversations and human feedback", 19)

svg = (
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" font-family="Segoe UI, Arial, sans-serif">'
    '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
    '<path d="M0 0 L10 5 L0 10 z" fill="#44545c"/></marker></defs>'
    f'<rect width="{W}" height="{H}" fill="#f6f9f9"/>{"".join(out)}</svg>'
)
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    page = Path(folder) / "chart.html"
    page.write_text(f"<!doctype html><meta charset=utf-8><style>body{{margin:0}}</style>{svg}", encoding="utf-8")
    subprocess.run([EDGE, "--headless=new", "--disable-gpu", f"--user-data-dir={folder}/profile", "--hide-scrollbars",
                    "--force-device-scale-factor=1.7", f"--window-size={W},{H}", f"--screenshot={OUT}", page.as_uri()],
                   check=True, capture_output=True, timeout=60)
print(OUT, OUT.stat().st_size)
