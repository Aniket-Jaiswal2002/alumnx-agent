"""Searches the Alumnx job board over MCP. Only the two search tools can be called, never the one that posts jobs."""
import asyncio
import logging
import re
from dataclasses import dataclass, fields, replace

from mcp import Client

BY_RESUME, BY_KEYWORD = "search_jobs_by_resume", "search_jobs_by_keyword"
ALLOWED = frozenset({BY_RESUME, BY_KEYWORD})
SEARCH_SECONDS = 15
TRIES = 2
RESUME_JOBS, KEYWORD_JOBS, WIDE = 15, 10, 50  # wide: a place or work mode will filter most of them out
URL = re.compile(r"https://(?:www\.)?alumnx\.com/jobs/([\w-]+)")

log = logging.getLogger(__name__)
# These libraries write the address they connect to in their logs, and the address is a personal secret.
for name in ("mcp", "client", "httpx", "httpx2", "httpcore", "httpcore2"):
    logging.getLogger(name).setLevel(logging.CRITICAL)


class JobsUnavailable(Exception):
    pass


class ToolNotAllowed(Exception):
    pass


@dataclass(frozen=True)
class Job:
    id: str
    title: str
    company: str = ""
    location: str = ""
    mode: str = ""
    experience: str = ""
    skills: tuple[str, ...] = ()
    url: str = ""


def parse(text: str) -> list[Job]:
    """The board replies with a numbered list in plain text."""
    jobs = []
    for entry in re.split(r"(?m)^\d+\. (?=\*\*)", text)[1:]:
        head, _, rest = entry.partition("\n")
        title = re.match(r"\*\*(.+?)\*\*(?:\s+at\s+(.+))?", head)
        found: dict[str, str] = {}
        label = None
        for line in rest.splitlines():
            for part in line.strip().split(" | "):  # places are also separated by " | "
                if named := re.match(r"(Mode|Location|Experience|Skills|Apply):\s*(.*)", part):
                    label = named[1]
                    found[label] = named[2].strip()
                elif label and part:
                    found[label] += f" | {part}"
        link = URL.fullmatch(found.get("Apply", ""))
        if not title or not link:
            continue
        jobs.append(Job(
            id=link[1], title=title[1].strip(), company=(title[2] or "").strip(), location=found.get("Location", ""),
            mode=found.get("Mode", ""), experience=found.get("Experience", ""), url=link[0],
            skills=tuple(s.strip() for s in found.get("Skills", "").split(",") if s.strip()),
        ))
    return jobs


def merge(lists: list[list[Job]]) -> list[Job]:
    """One entry per link. Each search leaves out different details, so they fill each other's gaps."""
    seen: dict[str, Job] = {}
    for job in (j for jobs in lists for j in jobs):
        if old := seen.get(job.url):
            job = replace(old, **{f.name: getattr(job, f.name) for f in fields(Job) if not getattr(old, f.name)})
        seen[job.url] = job
    return list(seen.values())


def _causes(e: BaseException) -> list[str]:
    return [c for x in e.exceptions for c in _causes(x)] if isinstance(e, BaseExceptionGroup) else [type(e).__name__]


class JobsClient:
    def __init__(self, url: str, seconds: float = SEARCH_SECONDS, connect=Client):
        self._url, self._seconds, self._connect = url, seconds, connect

    async def _call(self, session, tool: str, args: dict) -> list[Job]:
        """The only place a tool is called."""
        if tool not in ALLOWED:
            raise ToolNotAllowed(tool)
        result = await session.call_tool(tool, args)
        if result.is_error:
            raise JobsUnavailable
        return parse("\n".join(c.text for c in result.content if c.type == "text"))

    async def search(self, resume: str, keywords: list[str], wide: bool = False) -> list[Job]:
        """All searches over one connection, best matches first. The board refuses many connections at once."""
        try:
            async with asyncio.timeout(self._seconds):
                for attempt in range(TRIES):
                    try:
                        return await self._search(resume, keywords, wide)
                    except (Exception, BaseExceptionGroup) as e:
                        log.warning("Job search failed: %s", ", ".join(_causes(e)))  # the message may hold the link
                    if attempt + 1 < TRIES:
                        await asyncio.sleep(0.5)
        except TimeoutError:
            log.warning("Job search took over %s s", self._seconds)
        raise JobsUnavailable

    async def _search(self, resume: str, keywords: list[str], wide: bool) -> list[Job]:
        async with self._connect(self._url) as session:
            found = await asyncio.gather(
                self._call(session, BY_RESUME, {"resumeText": resume, "topN": WIDE if wide else RESUME_JOBS}),
                *(self._call(session, BY_KEYWORD, {"keyword": k, "topN": WIDE if wide else KEYWORD_JOBS}) for k in keywords),
                return_exceptions=True,
            )
        worked = [f for f in found if not isinstance(f, BaseException)]
        if not worked:
            raise JobsUnavailable
        return merge(worked)
