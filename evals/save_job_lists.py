"""Save what the job board returns for each made-up resume, so the job test doesn't change when the board does."""
import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from app.config import Settings  # noqa: E402
from app.jobs.portal import JobsClient, merge  # noqa: E402
from app.jobs.rank import keywords_for  # noqa: E402
from app.jobs.request import Ask, understand  # noqa: E402
from app.jobs.resume import BOARD_SKILLS, Profile  # noqa: E402

FILE = ROOT / "evals" / "job_cases.json"


async def main() -> None:
    cases, board = json.loads(FILE.read_text(encoding="utf-8")), JobsClient(Settings().alumnx_mcp_url)
    only = sys.argv[1:]  # case names. Without any, every list is saved again
    for case in (c for c in cases if not only or c["id"] in only):
        profile = Profile(**case["profile"]) if case["profile"] else None  # written by hand, searched the way the app does
        steps = case.get("then", [])
        asks = [Ask(), *(understand(s["text"], s["query"], s["use_resume"], Ask()) for s in steps)] if profile else [understand(s["text"], s["query"], False, Ask()) for s in steps]
        jobs = merge([await board.search(
            profile.as_text(BOARD_SKILLS) if profile and not ask.topic else ask.topic,
            [*keywords_for(None if ask.topic else profile, ask.topic), *ask.keywords()], bool(ask.places),
        ) for ask in asks])
        case["jobs"] = [asdict(j) for j in jobs]
        print(f"\n{case['id']}: {len(jobs)} jobs")
        for i, j in enumerate(jobs, 1):
            print(f"{i:2} {j.id} {j.title} | {j.company} | {j.location} | {j.experience} | {', '.join(j.skills)}")
    FILE.write_text(json.dumps(cases, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


asyncio.run(main())
