import asyncio
import logging
from typing import Annotated, Literal
from uuid import UUID, uuid4
from weakref import WeakValueDictionary

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from itsdangerous import BadSignature, URLSafeSerializer
from pydantic import BaseModel

from .chat import CONTEXT_MESSAGES, Reply
from .jobs.reader import MAX_BYTES, TOO_BIG, ResumeError
from .jobs.resume import read_file
from .stages import recording
from .store import UPLOADED

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

COOKIE = "bid"
ONE_YEAR = 365 * 24 * 3600
MAX_CHARS = 2000
MESSAGES_PER_WINDOW, WINDOW_MINUTES = 20, 10

_locks: WeakValueDictionary[UUID, asyncio.Lock] = WeakValueDictionary()


def _signer(request: Request) -> URLSafeSerializer:
    return URLSafeSerializer(request.app.state.settings.cookie_secret, salt="browser")


def browser_id(request: Request) -> UUID | None:
    """The signed cookie that stands in for a login."""
    try:
        return UUID(_signer(request).loads(request.cookies.get(COOKIE, "")))
    except (BadSignature, ValueError):
        return None


Browser = Annotated[UUID | None, Depends(browser_id)]


async def owned(conversation_id: UUID, request: Request, browser: Browser) -> UUID:
    if not browser or not await request.app.state.store.owns(browser, conversation_id):
        raise HTTPException(404, "Conversation not found")
    return conversation_id


Conversation = Annotated[UUID, Depends(owned)]


class NewMessage(BaseModel):
    text: str
    id: UUID | None = None  # chosen by the web app and reused on Retry, so a repeat is recognised


@router.get("/conversations")
async def list_conversations(request: Request, browser: Browser):
    return await request.app.state.store.conversations(browser) if browser else []


@router.post("/conversations")
async def create_conversation(request: Request, response: Response, browser: Browser):
    # The only place that sets the cookie. Two first requests at once could otherwise each set a different one.
    if not browser:
        browser = uuid4()
        response.set_cookie(
            COOKIE, _signer(request).dumps(str(browser)), max_age=ONE_YEAR, httponly=True, samesite="lax",
            secure=request.app.state.settings.cookie_secure,
        )
    return {"id": str(await request.app.state.store.create(browser))}


@router.get("/conversations/{conversation_id}")
async def get_conversation(request: Request, conversation: Conversation):
    return await request.app.state.store.get(conversation)


@router.post("/conversations/{conversation_id}/messages")
async def send_message(body: NewMessage, request: Request, conversation: Conversation, browser: Browser):
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Please type a message.")
    if "\x00" in text or any("\ud800" <= c <= "\udfff" for c in text):  # Postgres can't store these
        raise HTTPException(422, "Please type a message in plain text.")
    if len(text) > MAX_CHARS:
        raise HTTPException(422, "Please keep messages under 2,000 characters.")

    async def answer(history: list[dict], question_id: UUID) -> Reply:
        return await request.app.state.chat.reply(text, history, conversation, question_id)

    return await _respond(request, conversation, browser, body.id or uuid4(), text, answer)


@router.post("/conversations/{conversation_id}/resume")
async def upload_resume(id: UUID, request: Request, conversation: Conversation, browser: Browser):
    """The file is the request body, not a form, because form uploads are written to disk. It is dropped once read."""
    jobs = request.app.state.jobs
    if jobs is None:
        raise HTTPException(503, "Job search isn't switched on yet.")
    store = request.app.state.store
    if await store.asked_in(id) == conversation and (saved := await store.reply_to(id)):
        return saved
    await _check_rate(store, browser)
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > MAX_BYTES:
            raise HTTPException(413, TOO_BIG)
    try:
        text = await read_file(bytes(data))
    except ResumeError as e:
        raise HTTPException(422, str(e)) from None
    finally:
        data.clear()

    async def match(history: list[dict], question_id: UUID) -> Reply:
        return await jobs.upload(text, conversation, question_id)

    return await _respond(request, conversation, browser, id, UPLOADED, match)


class Feedback(BaseModel):
    value: Literal["happy", "neutral", "not_happy"] | None  # null takes it back


@router.put("/messages/{message_id}/feedback")
async def give_feedback(message_id: UUID, body: Feedback, request: Request, browser: Browser):
    if not browser or not await request.app.state.store.rate(browser, message_id, body.value):
        raise HTTPException(404, "Message not found")
    return {"value": body.value}


async def _check_rate(store, browser: UUID) -> None:
    if await store.sent_since(browser, WINDOW_MINUTES) >= MESSAGES_PER_WINDOW:
        raise HTTPException(429, "You've sent a lot of messages. Please wait a few minutes and try again.")


async def _respond(request: Request, conversation: UUID, browser: UUID, question_id: UUID, text: str, make_reply) -> dict:
    """Save the question, make the reply once, and save that too. A repeated id gets the saved reply."""
    store = request.app.state.store
    async with _locks.setdefault(conversation, asyncio.Lock()):
        asked_in = await store.asked_in(question_id)
        if asked_in and asked_in != conversation:
            raise HTTPException(409, "That message could not be sent. Please type it again.")
        if asked_in and (saved := await store.reply_to(question_id)):
            return saved
        if not asked_in:
            # One browser can send in several chats at once, so count and save under its own lock.
            async with _locks.setdefault(browser, asyncio.Lock()):
                await _check_rate(store, browser)
                await store.add_question(conversation, question_id, text)
        history = await store.recent(conversation, CONTEXT_MESSAGES, before=question_id)
        with recording() as recorder:
            try:
                reply = await make_reply(history, question_id)
            except Exception:
                log.exception("Reply failed")
                reply = Reply(kind="error", content="Something went wrong on my side. Please try that again.",
                              trace={"answered_by": "crashed", "ms": recorder.now_ms()})
            reply.trace |= recorder.trace()
        saved = await store.add_reply(conversation, question_id, reply)
    await request.app.state.sentiment.start()  # other chats that have gone quiet. It runs in the background
    return saved
