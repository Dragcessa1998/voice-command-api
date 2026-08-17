import json
import re
from typing import Any

from fastapi import HTTPException, status
from groq import Groq
from pydantic import ValidationError

from src.app.core.config import Settings
from src.app.schemas.voice import (
    InstructionPayload,
    TaskCreate,
    TaskReplace,
    TaskUpdate,
)

SYSTEM_PROMPT = """You are the intent router for a task-list API.
Return exactly one valid JSON object and no markdown or explanatory text.

The only allowed actions and shapes are:
- List tasks: {"endpoint":"/tasks","method":"GET","params":{}}
- Create a task: {"endpoint":"/tasks","method":"POST","params":{"title":"...","done":false}}
- Replace task N: {"endpoint":"/tasks/N","method":"PUT","params":{"title":"...","done":false}}
- Partially update task N: {"endpoint":"/tasks/N","method":"PATCH","params":{"title":"..."}} or params with done, or both
- Delete task N: {"endpoint":"/tasks/N","method":"DELETE","params":{}}

Rules:
- Replace N with the concrete positive integer task ID stated by the user.
- Never invent an ID. If an ID is required but absent, do not guess.
- Use PATCH with {"done":true} when the user asks to mark a task complete.
- Preserve the user's task title, removing only command phrasing.
- Understand equivalent requests in Spanish and English.
- Never return an endpoint or HTTP method outside the list above.
"""

_TASK_ENDPOINT = re.compile(r"^/tasks/([1-9]\d*)$")


def get_groq_client(settings: Settings) -> Groq:
    if settings.groq_api_key is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GROQ_API_KEY is not configured. Copy .env.example to .env and add it.",
        )
    return Groq(
        api_key=settings.groq_api_key.get_secret_value(),
        timeout=settings.request_timeout_seconds,
    )


def route_instruction_text(transcription: str, settings: Settings) -> InstructionPayload:
    client = get_groq_client(settings)
    try:
        completion = client.chat.completions.create(
            model=settings.groq_model,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": transcription},
            ],
        )
        content = completion.choices[0].message.content
        if not content:
            raise ValueError("Groq returned an empty response")
        raw_payload = json.loads(content)
        return validate_instruction_payload(raw_payload)
    except HTTPException:
        raise
    except (json.JSONDecodeError, ValidationError, ValueError, KeyError, IndexError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Groq returned an invalid routing response: {exc}",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Groq could not route the instruction.",
        ) from exc


def validate_instruction_payload(raw_payload: Any) -> InstructionPayload:
    instruction = InstructionPayload.model_validate(raw_payload)
    endpoint = instruction.endpoint.rstrip("/") or "/"
    params = instruction.params

    if endpoint == "/tasks":
        if instruction.method == "GET":
            normalized_params: dict[str, Any] = {}
        elif instruction.method == "POST":
            normalized_params = TaskCreate.model_validate(params).model_dump()
        else:
            raise ValueError(f"{instruction.method} requires a concrete task ID")
    else:
        match = _TASK_ENDPOINT.fullmatch(endpoint)
        if match is None:
            raise ValueError("endpoint must be /tasks or /tasks/<positive integer>")
        if instruction.method == "PUT":
            normalized_params = TaskReplace.model_validate(params).model_dump()
        elif instruction.method == "PATCH":
            normalized_params = TaskUpdate.model_validate(params).model_dump(exclude_none=True)
        elif instruction.method == "DELETE":
            normalized_params = {}
        else:
            raise ValueError(f"{instruction.method} is not valid for a concrete task")

    return InstructionPayload(
        endpoint=endpoint,
        method=instruction.method,
        params=normalized_params,
    )


def transcribe_audio(
    *,
    content: bytes,
    filename: str,
    content_type: str,
    language: str | None,
    settings: Settings,
) -> str:
    client = get_groq_client(settings)
    request: dict[str, Any] = {
        "file": (filename, content, content_type),
        "model": settings.groq_transcription_model,
        "response_format": "json",
        "temperature": 0,
    }
    if language is not None:
        request["language"] = language

    try:
        response = client.audio.transcriptions.create(**request)
        transcription = response.text.strip()
        if not transcription:
            raise ValueError("Groq returned an empty transcription")
        return transcription
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Groq could not transcribe the uploaded audio.",
        ) from exc
