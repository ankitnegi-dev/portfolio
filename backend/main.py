import json
import os
import secrets
import time
from collections import defaultdict, deque
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from context import build_system_prompt

# Configuration
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
PROXY_SECRET = os.environ.get("PROXY_SECRET")
# Using openai/gpt-oss-20b for high speed and low latency; can also use openai/gpt-oss-120b or qwen/qwen3.6-27b
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b")
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

FRONTEND_URL = os.environ.get("FRONTEND_URL", "*")

app = FastAPI(title="Portfolio Assistant API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_URL] if FRONTEND_URL != "*" else ["*"],
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=1000)


class ChatRequest(BaseModel):
    message: str = Field(max_length=500)
    history: list[ChatMessage] = []
    page: str | None = None


class ChatResponse(BaseModel):
    reply: str


def _clean(text: str) -> str:
    text = text.replace("—", " - ").replace("–", " - ")
    text = text.replace("_", "")  # underscores stripped - italics aren't supported in the UI
    return text


# In-memory sliding-window rate limiter. Render's free tier runs a single
# instance, so process memory is shared by every request. Counters reset when
# the process restarts and are not shared across multiple workers/replicas.
RATE_LIMIT_PER_MINUTE = 10
RATE_LIMIT_PER_HOUR = 60
RATE_LIMIT_GLOBAL_PER_HOUR = 300

_ip_requests: dict[str, deque[float]] = defaultdict(deque)
_global_requests: deque[float] = deque()


def _prune(times: deque[float], window: float, now: float) -> None:
    while times and now - times[0] >= window:
        times.popleft()


def _check_rate_limit(client_ip: str) -> int | None:
    """Return Retry-After seconds when limited, else record and return None."""
    now = time.monotonic()
    per_ip = _ip_requests[client_ip]
    _prune(per_ip, 3600, now)
    _prune(_global_requests, 3600, now)

    minute_count = sum(1 for t in per_ip if now - t < 60)
    if minute_count >= RATE_LIMIT_PER_MINUTE:
        oldest = next(t for t in per_ip if now - t < 60)
        return max(1, int(60 - (now - oldest)) + 1)
    if len(per_ip) >= RATE_LIMIT_PER_HOUR:
        return max(1, int(3600 - (now - per_ip[0])) + 1)
    if len(_global_requests) >= RATE_LIMIT_GLOBAL_PER_HOUR:
        return max(1, int(3600 - (now - _global_requests[0])) + 1)

    per_ip.append(now)
    _global_requests.append(now)
    return None


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    # accepts HEAD as well as GET - uptime monitors (UptimeRobot, Render's
    # own health checks, etc.) commonly send lightweight HEAD requests by
    # default, and a GET-only route would 405 on those
    return {"status": "ok"}


async def _build_messages(req: ChatRequest) -> list[dict]:
    system_prompt = await build_system_prompt(req.page)
    messages = [{"role": "system", "content": system_prompt}]
    for turn in req.history[-6:]:  # Keep recent context window small
        messages.append({"role": turn.role, "content": turn.content})
    messages.append({"role": "user", "content": req.message})
    return messages


async def chat_guard(
    req: ChatRequest,
    x_proxy_secret: str | None = Header(default=None),
    x_client_ip: str | None = Header(default=None),
) -> ChatRequest:
    """Shared auth, rate limit and config checks for both chat routes."""
    if (
        not PROXY_SECRET
        or not x_proxy_secret
        or not secrets.compare_digest(
            x_proxy_secret.encode("utf-8"), PROXY_SECRET.encode("utf-8")
        )
    ):
        raise HTTPException(status_code=401, detail="Unauthorized.")

    retry_after = _check_rate_limit(x_client_ip or "unknown")
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many requests.",
            headers={"Retry-After": str(retry_after)},
        )

    if not GROQ_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="GROQ_API_KEY is not configured on the server.",
        )

    return req


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest = Depends(chat_guard)):
    messages = await _build_messages(req)

    payload = {
        "model": GROQ_MODEL,
        "messages": messages,
        "temperature": 0.4,
        "max_tokens": 400,
    }

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                GROQ_URL,
                headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(
            status_code=502, detail=f"Upstream model error: {e.response.text}"
        )
    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"Upstream request failed: {e}")

    reply = data["choices"][0]["message"]["content"]
    reply = _clean(reply)
    reply = " ".join(reply.split())
    return ChatResponse(reply=reply)


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest = Depends(chat_guard)):
    messages = await _build_messages(req)

    payload = {
        "model": GROQ_MODEL,
        "messages": messages,
        "temperature": 0.4,
        "max_tokens": 400,
        "stream": True,
    }

    async def event_generator():
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                async with client.stream(
                    "POST",
                    GROQ_URL,
                    headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
                    json=payload,
                ) as resp:
                    if resp.status_code != 200:
                        body = await resp.aread()
                        error_msg = body.decode(errors="ignore")
                        yield f"data: {json.dumps({'error': error_msg})}\n\n"
                        yield "data: [DONE]\n\n"
                        return

                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        chunk = line[len("data: "):].strip()
                        if chunk == "[DONE]":
                            break
                        try:
                            data = json.loads(chunk)
                        except json.JSONDecodeError:
                            continue
                        choices = data.get("choices") or [{}]
                        content = choices[0].get("delta", {}).get("content")
                        if content:
                            yield f"data: {json.dumps({'content': _clean(content)})}\n\n"
        except httpx.RequestError as e:
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
        finally:
            yield "data: [DONE]\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")