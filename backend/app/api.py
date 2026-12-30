import asyncio
import logging
from typing import Annotated
from uuid import UUID, uuid4
from weakref import WeakValueDictionary

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from itsdangerous import BadSignature, URLSafeSerializer
from pydantic import BaseModel

from .chat import CONTEXT_MESSAGES, Reply

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

COOKIE = "bid"
ONE_YEAR = 365 * 24 * 3600
MAX_CHARS = 2000
MESSAGES_PER_WINDOW, WINDOW_MINUTES = 20, 10

_locks: WeakValueDictionary[UUID, asyncio.Lock] = WeakValueDictionary()


def browser_id(request: Request, response: Response) -> UUID:
    """The signed cookie that stands in for a login."""
    settings = request.app.state.settings
    signer = URLSafeSerializer(settings.cookie_secret, salt="browser")
    try:
        return UUID(signer.loads(request.cookies.get(COOKIE, "")))
    except (BadSignature, ValueError):
        new = uuid4()
        response.set_cookie(
            COOKIE, signer.dumps(str(new)), max_age=ONE_YEAR, httponly=True, samesite="lax", secure=settings.cookie_secure
        )
        return new


Browser = Annotated[UUID, Depends(browser_id)]


async def owned(conversation_id: UUID, request: Request, browser: Browser) -> UUID:
    if not await request.app.state.store.owns(browser, conversation_id):
        raise HTTPException(404, "Conversation not found")
    return conversation_id


Conversation = Annotated[UUID, Depends(owned)]


class NewMessage(BaseModel):
    text: str


@router.get("/conversations")
async def list_conversations(request: Request, browser: Browser):
    return await request.app.state.store.conversations(browser)


@router.post("/conversations")
async def create_conversation(request: Request, browser: Browser):
    return {"id": str(await request.app.state.store.create(browser))}


@router.get("/conversations/{conversation_id}")
async def get_conversation(request: Request, conversation: Conversation):
    return await request.app.state.store.get(conversation)


@router.post("/conversations/{conversation_id}/messages")
async def send_message(body: NewMessage, request: Request, conversation: Conversation, browser: Browser):
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Please type a message.")
    if "\x00" in text:
        raise HTTPException(422, "Please type a message in plain text.")
    if len(text) > MAX_CHARS:
        raise HTTPException(422, "Please keep messages under 2,000 characters.")

    store, chat = request.app.state.store, request.app.state.chat
    async with _locks.setdefault(conversation, asyncio.Lock()):
        if await store.sent_since(browser, WINDOW_MINUTES) >= MESSAGES_PER_WINDOW:
            raise HTTPException(429, "You've sent a lot of messages. Please wait a few minutes and try again.")
        history = await store.recent(conversation, CONTEXT_MESSAGES)
        question_id = await store.add_question(conversation, text)
        try:
            reply = await chat.reply(text, history, conversation, question_id)
        except Exception:
            log.exception("Reply failed")
            reply = Reply(kind="error", content="Something went wrong on my side. Please try that again.")
        return await store.add_reply(conversation, question_id, reply)
