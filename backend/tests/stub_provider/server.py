"""Local OpenAI Chat Completions double. All exercise content is synthetic."""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

app = FastAPI()


def select(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> tuple[str, dict[str, Any]] | None:
    if messages and messages[-1].get("role") == "tool":
        return None
    tool_names = {item.get("function", {}).get("name") for item in tools}
    started = any(call.get("function", {}).get("name") == "start_section"
                  for message in messages for call in message.get("tool_calls", []) or [])
    state = str(messages[-1].get("content", "")) if messages else ""
    active = "Aktueller Abschnitt:" in state
    none_active = "Kein Abschnitt in Arbeit." in state
    # The Chat adapter maps the trailing developer state to a user message. It is
    # not the learner's message; after a tool result there is no state message.
    history = messages[:-1] if messages and messages[-1].get("role") == "user" else messages
    user = next((m.get("content", "") for m in reversed(history) if m.get("role") == "user"), "")
    if not isinstance(user, str):
        user = " ".join(p.get("text", "") for p in user if isinstance(p, dict))
    text = user.casefold()
    if "start_section" in tool_names and ("start_section" in text or none_active or (not started and not active)):
        return "start_section", {"section_id": "uebungen"}
    if text.startswith("antwort zu "):
        return None
    if "propose_answer" in tool_names and "chatantwort" in text:
        match = re.search(r"\b\d+(?:[,.]\d+)?(?:\s*m)?\b", user)
        for message in reversed(history):
            if message.get("role") != "tool":
                continue
            try:
                output = json.loads(message.get("content", ""))
            except (TypeError, ValueError):
                continue
            if match and isinstance(output, dict) and isinstance(output.get("exercise_id"), str):
                return "propose_answer", {"exercise_id": output["exercise_id"], "answer": match.group()}
        return None
    if "auswahl" in text:
        return "display_board", {"card": {"kind": "check_question", "question": "Welche Zahl?",
            "options": [{"id": "A", "text": "A"}, {"id": "B", "text": "B"}, {"id": "C", "text": "C"}],
            "check": {"exercise": "6.1.2"}}}
    if "variante" in text:
        return "display_board", {"card": {"kind": "exercise", "title": "Variante", "statement": "Berechne.",
            "check": {"task": {"kind": "number", "evaluate": "2*x", "at": "3", "variable": "x"}}}}
    if "aufgabe" in text or "check.exercise" in text or "langsam" in text:
        check = {"exercise": "6.1.1"}
        if "record_result" in tool_names:
            check["chapter"] = 2 if "kapitel 2" in text else 1
        return "display_board", {"card": {"kind": "exercise", "title": "Weg", "statement": "Berechne.",
            "check": check}}
    return None


def frame(delta: dict[str, Any], finish: str | None = None) -> bytes:
    chunk = {"id": "stub", "object": "chat.completion.chunk", "created": 0, "model": "stub",
             "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode()


async def stream(payload: dict[str, Any]) -> AsyncIterator[bytes]:
    messages = payload.get("messages", [])
    call = select(messages, payload.get("tools", []))
    if call:
        name, args = call
        yield frame({"role": "assistant", "tool_calls": [{"index": 0, "id": "call_stub", "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]})
        yield frame({}, "tool_calls")
    else:
        yield frame({"role": "assistant", "content": "Schauen wir uns das an. "})
        if any("langsam" in str(m.get("content", "")).casefold() for m in messages[-8:]):
            await asyncio.sleep(4)
        yield frame({"content": "Du bist dran."})
        yield frame({}, "stop")
    yield b"data: [DONE]\n\n"


@app.post("/v1/chat/completions")
async def completions(request: Request) -> StreamingResponse:
    return StreamingResponse(stream(await request.json()), media_type="text/event-stream")
