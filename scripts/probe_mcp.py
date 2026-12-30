"""Show how the two Alumnx job search tools want to be called, and save what they return as test fixtures.

Only the two search tools are ever called. The personal MCP link is never printed or saved.
Run from the project folder: .venv/Scripts/python scripts/probe_mcp.py
"""
import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from mcp import Client  # noqa: E402

from app.config import Settings  # noqa: E402

FIXTURES = ROOT / "backend" / "tests" / "fixtures" / "mcp"
INPUTS = {
    "search_jobs_by_keyword": "AI Engineer",
    "search_jobs_by_resume": "AI engineer, 3 years. Skills: Python, FastAPI, LangChain, RAG, PostgreSQL, Docker.",
}


async def main() -> None:
    url = Settings().alumnx_mcp_url
    if not url:
        sys.exit("ALUMNX_MCP_URL is not set in .env")
    secrets = [url, *(part for part in urlsplit(url).path.split("/") if len(part) > 8)]

    def clean(text: str) -> str:
        for secret in secrets:
            text = text.replace(secret, "[removed]")
        return text

    try:
        async with asyncio.timeout(45), Client(url) as client:
            tools = {t.name: t.model_dump(mode="json") for t in (await client.list_tools()).tools}
            print("Tools offered:", ", ".join(tools))
            FIXTURES.mkdir(parents=True, exist_ok=True)
            for name, value in INPUTS.items():
                schema = tools[name].get("input_schema") or tools[name].get("inputSchema") or {}
                print(f"\n{name}\n{clean(json.dumps(schema, indent=2))}")
                required = schema.get("required") or list(schema.get("properties", {}))[:1]
                if len(required) != 1:
                    print("Not called: it needs more than one input, so check the format above first.")
                    continue
                result = clean((await client.call_tool(name, {required[0]: value})).model_dump_json(indent=2))
                (FIXTURES / f"{name}.json").write_text(result, encoding="utf-8")
                print(result[:1500])
    except Exception as e:
        sys.exit(clean(f"{type(e).__name__}: {e}"))


asyncio.run(main())
