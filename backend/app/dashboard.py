"""What the dashboard shows: how the agent is doing, how each reply was made, and how accurate it is."""
import hashlib
import hmac
import time
from collections import defaultdict
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel

COOKIE, SESSION_SECONDS = "dash", 12 * 3600
WINDOW_SECONDS, TRIES_EACH, TRIES_ALL = 600, 5, 200
wrong_tries: dict[str, list[float]] = defaultdict(list)

Problem = Literal["", "blocked", "fallbacks", "timeouts", "busy"]

# One row per reply. Each problem column is 0 or 1, so sums count messages.
TURNS = """
with turns as (
  select a.id, a.conversation_id, a.created_at, a.kind, a.category, a.content as reply, a.meta, q.id as question_id, q.created_at as asked_at,
         q.content as question, coalesce(u.tokens, 0)::int as tokens, coalesce(u.cost, 0)::float as cost_usd,
         (a.meta #>> '{trace,ms}')::int as ms,
         (coalesce(a.meta #>> '{trace,check,result}', '') = 'blocked')::int as blocked,
         (coalesce(a.meta #>> '{trace,answered_by}', '') in ('busy', 'closest_section'))::int as busy,
         coalesce(u.timed_out, false)::int as timeouts,
         (exists (select 1 from provider_events e where e.message_id = q.id and e.to_model is not null))::int as fallbacks
  from messages a
  join messages q on q.id = (a.meta ->> 'question_id')::uuid
  left join lateral (
    select sum(input_tokens + output_tokens) as tokens, sum(cost_usd) as cost, bool_or(error = 'timeout') as timed_out
    from llm_calls where message_id = q.id
  ) u on true
  where a.role = 'assistant'
)
"""
VALUES = ("happy", "neutral", "not_happy")
IST = "at time zone 'Asia/Kolkata'"
# A person's own word beats a guess, so a chat with any feedback is left out of the AI counts.
AI_COUNTED = "not exists (select 1 from feedback f where f.conversation_id = s.conversation_id)"
SINCE = "created_at > now() - make_interval(days => $1)"


def _signer(request: Request) -> URLSafeTimedSerializer:
    # The passcode is part of the salt, so changing it signs everyone out.
    settings = request.app.state.settings
    salt = hashlib.sha256(settings.dashboard_passcode.encode()).hexdigest()
    return URLSafeTimedSerializer(settings.cookie_secret, salt=f"dashboard-{salt}")


def signed_in(request: Request) -> None:
    try:
        if not request.app.state.settings.dashboard_passcode:
            raise BadSignature("No passcode is set")
        _signer(request).loads(request.cookies.get(COOKIE, ""), max_age=SESSION_SECONDS)
    except BadSignature:
        raise HTTPException(401, "Please enter the passcode.") from None


open_router = APIRouter(prefix="/api/dashboard")
router = APIRouter(prefix="/api/dashboard", dependencies=[Depends(signed_in)])


class Login(BaseModel):
    passcode: str


@open_router.post("/login")
async def login(body: Login, request: Request, response: Response):
    settings = request.app.state.settings
    if not settings.dashboard_passcode:
        raise HTTPException(503, "The dashboard has no passcode yet. Set DASHBOARD_PASSCODE.")
    who, now = request.client.host if request.client else "", time.monotonic()
    for key in list(wrong_tries):
        wrong_tries[key] = [t for t in wrong_tries[key] if now - t < WINDOW_SECONDS]
        if not wrong_tries[key]:
            del wrong_tries[key]
    if len(wrong_tries.get(who, [])) >= TRIES_EACH or sum(map(len, wrong_tries.values())) >= TRIES_ALL:
        raise HTTPException(429, "Too many wrong passcodes. Please wait 10 minutes.")
    if not hmac.compare_digest(body.passcode.encode(), settings.dashboard_passcode.encode()):
        wrong_tries[who].append(now)
        raise HTTPException(401, "That passcode isn't right.")
    response.set_cookie(
        COOKIE, _signer(request).dumps("ok"), max_age=SESSION_SECONDS, httponly=True, samesite="strict",
        secure=settings.cookie_secure, path="/api/dashboard",
    )
    return {"ok": True}


def _days(days: int = 7) -> int:
    return min(max(days, 1), 90)


Window = Annotated[int, Depends(_days)]


@router.get("/summary")
async def summary(request: Request, days: Window):
    pool = request.app.state.pool
    totals = await pool.fetchrow(
        TURNS + f"""select count(distinct conversation_id) as conversations, count(*) as messages,
        coalesce(sum(tokens), 0) as tokens, coalesce(sum(cost_usd), 0) as cost_usd, coalesce(avg(ms), 0)::int as avg_ms,
        coalesce(sum(blocked), 0) as blocked, coalesce(sum(fallbacks), 0) as fallbacks,
        coalesce(sum(timeouts), 0) as timeouts, coalesce(sum(busy), 0) as busy from turns where {SINCE}""", days,
    )
    by_day = await pool.fetch(
        TURNS + f"""select to_char(created_at at time zone 'Asia/Kolkata', 'YYYY-MM-DD') as day, count(*) as messages,
        sum(cost_usd) as cost_usd from turns where {SINCE} group by 1 order by 1""", days,
    )
    # Calls are matched to replies in the same window, so these rows add up to the totals.
    stages = await pool.fetch(
        TURNS + f"""select c.stage, c.provider, c.model, count(*) as calls, count(*) filter (where c.status <> 'ok') as failed,
        coalesce(avg(c.latency_ms) filter (where c.status = 'ok'), 0)::int as avg_ms,
        sum(c.input_tokens + c.output_tokens)::int as tokens, sum(c.cost_usd)::float as cost_usd
        from llm_calls c join turns t on t.question_id = c.message_id
        where t.{SINCE} group by 1, 2, 3 order by 1 desc, cost_usd desc""", days,
    )
    reasons = await pool.fetch(
        TURNS + f"""select e.reason, count(distinct e.message_id) as count from provider_events e
        join turns t on t.question_id = e.message_id where e.to_model is not null and t.{SINCE}
        group by 1 order by 2 desc, 1""", days,
    )
    categories = await pool.fetch(
        TURNS + f"""select category, count(*) as count from turns where category is not null and {SINCE}
        group by 1 order by 2 desc, 1""", days,
    )
    today = await pool.fetchrow(
        TURNS + f"""select count(*) as messages, coalesce(sum(cost_usd), 0) as cost_usd, coalesce(avg(ms), 0)::int as avg_ms
        from turns where (created_at {IST})::date = (now() {IST})::date""",
    )
    scoring_cost = await pool.fetchval(
        f"select coalesce(sum(cost_usd), 0)::float from llm_calls where stage = 'sentiment' and {SINCE}", days,
    )
    # A chat is dated by its last message, not by when the AI got round to judging it.
    human = await pool.fetch(
        f"select to_char(created_at {IST}, 'YYYY-MM-DD') as day, value, count(*) as count from feedback where {SINCE} group by 1, 2", days,
    )
    ai = await pool.fetch(
        f"""select to_char(scored_through {IST}, 'YYYY-MM-DD') as day, value, count(*) as count from sentiment s
        where scored_through > now() - make_interval(days => $1) and {AI_COUNTED} group by 1, 2""", days,
    )
    none = dict.fromkeys(VALUES, 0)
    totals_by, by_date = {"human": none.copy(), "ai": none.copy()}, defaultdict(lambda: {"human": none.copy(), "ai": none.copy()})
    for who, rows in (("human", human), ("ai", ai)):
        for r in rows:
            totals_by[who][r["value"]] += r["count"]
            by_date[r["day"]][who][r["value"]] += r["count"]
    return {
        "totals": dict(totals), "today": dict(today), "days": [dict(r) for r in by_day], "stages": [dict(r) for r in stages],
        "reasons": [dict(r) for r in reasons], "categories": [dict(r) for r in categories],
        "human_feedback": totals_by["human"], "ai_sentiment": totals_by["ai"], "scoring_cost_usd": scoring_cost,
        "satisfaction_days": [{"day": d} | by_date[d] for d in sorted(by_date)],
        "scoring": await request.app.state.sentiment.start(idle_minutes=0),  # true: ask again shortly for the new ones
    }


@router.get("/conversations")
async def conversations(request: Request, days: Window, only: Problem = ""):
    rows = await request.app.state.pool.fetch(
        TURNS + f"""select c.id, c.title, max(t.created_at) as last, count(*) as messages, sum(t.tokens) as tokens,
        sum(t.cost_usd) as cost_usd, sum(blocked) as blocked, sum(fallbacks) as fallbacks, sum(timeouts) as timeouts,
        sum(busy) as busy from turns t join conversations c on c.id = t.conversation_id
        where t.{SINCE} group by c.id {f'having sum({only}) > 0' if only else ''} order by last desc limit 100""", days,
    )
    return [dict(r) | {"id": str(r["id"]), "last": r["last"].isoformat()} for r in rows]


@router.get("/conversations/{conversation_id}")
async def conversation(request: Request, conversation_id: UUID):
    pool = request.app.state.pool
    title = await pool.fetchval("select title from conversations where id = $1", conversation_id)
    if title is None:
        raise HTTPException(404, "Conversation not found")
    turns = await pool.fetch(TURNS + "select * from turns where conversation_id = $1 order by created_at", conversation_id)
    asked = [t["question_id"] for t in turns]
    calls = await pool.fetch(
        "select message_id, created_at, stage, provider, model, status, error, latency_ms as ms, input_tokens, cached_tokens, "
        "output_tokens, cost_usd::float as cost_usd from llm_calls where message_id = any($1)", asked,
    )
    switches = await pool.fetch(
        "select message_id, created_at, stage, from_provider, from_model, to_provider, to_model, reason from provider_events where message_id = any($1)", asked,
    )
    given = {r["message_id"]: r["value"] for r in await pool.fetch(
        "select message_id, value from feedback where conversation_id = $1", conversation_id)}
    guess = await pool.fetchrow("select value, reason from sentiment where conversation_id = $1", conversation_id)
    steps = defaultdict(list)
    for kind, rows in (("call", calls), ("switch", switches)):
        for r in rows:
            steps[r["message_id"]].append({"type": kind} | dict(r))
    messages = []
    for t in turns:
        trace = t["meta"].get("trace", {})
        messages.append({
            "id": str(t["id"]), "at": t["created_at"].isoformat(), "question": t["question"], "reply": t["reply"],
            "kind": t["kind"], "category": t["category"], "feedback": given.get(t["id"]), "sources": t["meta"].get("sources", []),
            "route": trace.get("route"), "sorted_by": trace.get("sorted_by"), "answered_by": trace.get("answered_by"),
            "check": trace.get("check"), "search": trace.get("search"), "jobs": trace.get("jobs"), "ms": t["ms"], "tokens": t["tokens"], "cost_usd": t["cost_usd"],
            "blocked": t["blocked"], "fallbacks": t["fallbacks"], "timeouts": t["timeouts"], "busy": t["busy"],
            "steps": [
                {k: v for k, v in s.items() if k not in ("message_id", "created_at")}
                | {"start_ms": max(0, int((s["created_at"] - t["asked_at"]).total_seconds() * 1000))}
                for s in sorted(steps[t["question_id"]], key=lambda s: s["created_at"])
            ],
        })
    return {"id": str(conversation_id), "title": title, "messages": messages,
            "ai_sentiment": dict(guess) | {"counted": not given} if guess else None}


@router.get("/budget")
async def budget(request: Request):
    """What is left on the organiser's key, or null if that key is not set."""
    found = request.app.state.budget
    return await found.status() if found else None


@router.get("/evals")
async def evals(request: Request):
    """Every run, newest first. Only the newest of each kind carries its questions."""
    rows = await request.app.state.pool.fetch("select * from eval_runs order by created_at desc limit 50")
    runs, seen = [], set()
    for r in rows:
        details = r["results"]
        run = {
            "id": str(r["id"]), "kind": r["kind"], "model": r["model"], "total": r["total"], "passed": r["passed"],
            "at": r["created_at"].isoformat(),
        } | {k: details.get(k) for k in ("unsupported", "asked_again", "median_ms", "cost_usd", "per_query", "searched", "section_hits", "fact_hits")}
        if r["kind"] not in seen:
            seen.add(r["kind"])
            run["results"] = details["results"]
        runs.append(run)
    return {"runs": runs}
