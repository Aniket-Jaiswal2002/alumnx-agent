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
from app.jobs.portal import JobsClient  # noqa: E402
from app.jobs.rank import keywords_for  # noqa: E402
from app.jobs.resume import Profile  # noqa: E402

FILE = ROOT / "evals" / "job_cases.json"


async def main() -> None:
    cases, board = json.loads(FILE.read_text(encoding="utf-8")), JobsClient(Settings().alumnx_mcp_url)
    for case in cases:
        profile = Profile(**case["profile"])  # written by hand, searched the way the app does
        jobs = await board.search(profile.as_text(), keywords_for(profile, ""))
        case["jobs"] = [asdict(j) for j in jobs]
        print(f"\n{case['id']}: {len(jobs)} jobs")
        for i, j in enumerate(jobs, 1):
            print(f"{i:2} {j.id} {j.title} | {j.company} | {j.location} | {j.experience} | {', '.join(j.skills)}")
    FILE.write_text(json.dumps(cases, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


asyncio.run(main())
