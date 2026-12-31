"""Each provider's real SDK talks to a local server, so the request and response formats are exercised."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.llm.base import BadOutput, Out, Overloaded, ProviderError, RateLimited, Usage
from app.llm import gemini
from app.llm.gemini import Gemini
from app.llm.groq import Groq
from app.services import build_llm


class Word(Out):
    word: str


HISTORY = [
    {"role": "system", "content": "rules"},
    {"role": "user", "content": "one"},
    {"role": "assistant", "content": "two"},
    {"role": "user", "content": "three"},
]


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            srv.seen.append((self.path, json.loads(self.rfile.read(int(self.headers["content-length"])))))
            status, headers, body = srv.reply
            time.sleep(srv.delay)
            data = json.dumps(body).encode()
            self.send_response(status)
            for k, v in {"content-type": "application/json", "content-length": str(len(data)), **headers}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.delay, srv.seen, srv.url = 0, [], f"http://127.0.0.1:{srv.server_port}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()


def groq_reply(content, **headers):
    return 200, headers, {
        "id": "x", "object": "chat.completion", "created": 1, "model": "openai/gpt-oss-120b",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 90, "completion_tokens": 12, "total_tokens": 102,
                  "prompt_tokens_details": {"cached_tokens": 64}},
    }


def gemini_reply(text):
    return 200, {}, {
        "candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 90, "cachedContentTokenCount": 64, "candidatesTokenCount": 12,
                          "thoughtsTokenCount": 30, "totalTokenCount": 132},
    }


async def test_groq_request_and_usage(server):
    server.reply = groq_reply('{"word": "hi"}', **{"x-ratelimit-remaining-requests": "42"})
    done = await Groq("key", base_url=server.url).complete("openai/gpt-oss-120b", HISTORY, Word)
    assert done.value.word == "hi"
    assert done.usage == Usage(90, 64, 12)
    assert done.remaining_requests == 42
    [(_, body)] = server.seen
    assert body["messages"] == HISTORY
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["response_format"]["json_schema"]["schema"]["additionalProperties"] is False


async def test_gemini_request_and_usage(server):
    server.reply = gemini_reply('{"word": "hi"}')
    done = await Gemini("key", base_url=server.url).complete("gemini-helium", HISTORY, Word)
    assert done.value.word == "hi"
    assert done.usage == Usage(90, 64, 42)  # thinking tokens are billed as output
    [(path, body)] = server.seen
    assert path.endswith("models/gemini-helium:generateContent")  # the organiser's proxy supports no other call
    assert body["systemInstruction"]["parts"][0]["text"] == "rules"
    assert [(c["role"], c["parts"][0]["text"]) for c in body["contents"]] == [("user", "one"), ("model", "two"), ("user", "three")]
    config = body["generationConfig"]
    assert config["responseMimeType"] == "application/json" and config["responseJsonSchema"]["required"] == ["word"]
    assert config["temperature"] == 0  # the same question should get the same answer
    assert config["maxOutputTokens"] <= 4096 and "low" in str(config["thinkingConfig"]).lower()


async def test_a_gemini_call_that_hangs_is_a_timeout(server, monkeypatch):
    monkeypatch.setattr(gemini, "TIMEOUT_SECONDS", 0.3)
    server.reply, server.delay = gemini_reply('{"word": "hi"}'), 1
    with pytest.raises(ProviderError, match="timed out"):
        await Gemini("key", base_url=server.url).complete("gemini-helium", HISTORY, Word)


@pytest.mark.parametrize("make, reply", [(Groq, groq_reply), (Gemini, gemini_reply)])
async def test_errors_are_translated_and_not_retried_by_the_sdk(server, make, reply):
    provider = make("key", base_url=server.url)
    for status, error, retry in [
        (429, RateLimited, None), (500, ProviderError, True), (503, Overloaded, True), (401, ProviderError, False)
    ]:
        server.seen.clear()
        server.reply = (status, {}, {"error": {"message": "no", "code": status, "status": "X"}})
        with pytest.raises(error) as e:
            await provider.complete(provider.model_for("answer"), HISTORY, Word)
        assert len(server.seen) == 1
        if retry is not None:
            assert e.value.retry is retry
    server.reply = reply('{"nope": 1}')
    with pytest.raises(BadOutput) as e:
        await provider.complete(provider.model_for("answer"), HISTORY, Word)
    assert e.value.usage.input_tokens == 90


def test_model_order_is_flash_lite_then_groq_then_helium(settings):
    keys = {"gemini_api_key": "a", "groq_api_key": "b"}
    models = lambda s, **o: [p.model_for("answer") for p in build_llm(s, None, **o).providers]  # noqa: E731
    both = settings.model_copy(update=keys)
    assert models(both) == ["gemini-3.1-flash-lite", "openai/gpt-oss-120b", "gemini-helium"]
    assert models(both, fallback=False) == ["gemini-3.1-flash-lite"]  # evals measure one model
    assert models(settings.model_copy(update={"groq_api_key": "b"})) == ["openai/gpt-oss-120b"]
    assert models(settings.model_copy(update={"gemini_api_key": "a"})) == ["gemini-3.1-flash-lite", "gemini-helium"]


@pytest.mark.parametrize("make", [Groq, Gemini])
async def test_the_wait_a_provider_asks_for_is_passed_on(server, make):
    provider = make("key", base_url=server.url)
    for header, seconds in [("63125", 63125), ("7.5", 7.5), ("soon", None)]:
        server.reply = (429, {"retry-after": header}, {"error": {"message": "no", "code": 429, "status": "X"}})
        with pytest.raises(RateLimited) as e:
            await provider.complete(provider.model_for("answer"), HISTORY, Word)
        assert e.value.retry_after == seconds
