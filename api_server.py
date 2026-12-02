"""Local HTTP API for the existing JARVIS chat assistant."""

import asyncio

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from jarvis.brain import ask_jarvis

app = FastAPI(title="JARVIS Local API", version="1.0.0")
_chat_lock = asyncio.Lock()


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, description="Message for JARVIS")


class ChatResponse(BaseModel):
    response: str


@app.post("/api/v1/chat", response_model=ChatResponse)
async def chat(payload: ChatRequest) -> ChatResponse:
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="message must not be blank")

    # JarvisBrain keeps conversation history in a singleton. Serialize calls so
    # concurrent requests do not interleave updates to that shared history.
    async with _chat_lock:
        response = await run_in_threadpool(ask_jarvis, message)
    return ChatResponse(response=response)
