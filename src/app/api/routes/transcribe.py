import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from src.app.api.routes.tasks import (
    create_task,
    delete_task,
    get_tasks,
    replace_task,
    update_task,
)
from src.app.core.config import Settings, get_settings
from src.app.schemas.voice import (
    InstructionPayload,
    InstructionRequest,
    TaskCreate,
    TaskReplace,
    TaskUpdate,
    TranscribeFlowResponse,
)
from src.app.services.groq import route_instruction_text, transcribe_audio
from src.app.utils.language import normalize_transcription_language

router = APIRouter(tags=["transcribe"])


@router.get("/")
async def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/transcribe", response_model=TranscribeFlowResponse)
async def transcribe_and_run_flow(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> TranscribeFlowResponse:
    transcription = await read_transcription(request, settings)
    instruction = route_instruction_text(transcription, settings)
    result = execute_instruction(instruction)
    return TranscribeFlowResponse(
        transcription=transcription,
        instruction=instruction,
        result=result,
    )


async def read_transcription(request: Request, settings: Settings) -> str:
    content_type = request.headers.get("content-type", "").lower()
    if content_type.startswith("application/json"):
        try:
            payload = InstructionRequest.model_validate(await request.json())
        except (ValueError, ValidationError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="JSON body must contain a non-empty transcription field.",
            ) from exc
        return payload.transcription.strip()

    if not content_type.startswith("multipart/form-data"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Use application/json or multipart/form-data.",
        )

    form = await request.form()
    uploaded = form.get("file")
    if not isinstance(uploaded, UploadFile):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Multipart body must include an audio file field named 'file'.",
        )
    try:
        content = await uploaded.read()
    finally:
        await uploaded.close()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The uploaded audio file is empty.",
        )
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="The uploaded audio file exceeds 25 MB.",
        )

    language = normalize_transcription_language(form.get("language"))
    return transcribe_audio(
        content=content,
        filename=uploaded.filename or "command.webm",
        content_type=uploaded.content_type or "application/octet-stream",
        language=language,
        settings=settings,
    )


def execute_instruction(instruction: InstructionPayload) -> Any:
    if instruction.endpoint == "/tasks":
        if instruction.method == "GET":
            return get_tasks()
        if instruction.method == "POST":
            return create_task(TaskCreate.model_validate(instruction.params))

    match = re.fullmatch(r"/tasks/([1-9]\d*)", instruction.endpoint)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Instruction contains an unsupported endpoint.",
        )

    task_id = int(match.group(1))
    if instruction.method == "PUT":
        return replace_task(task_id, TaskReplace.model_validate(instruction.params))
    if instruction.method == "PATCH":
        return update_task(task_id, TaskUpdate.model_validate(instruction.params))
    if instruction.method == "DELETE":
        return delete_task(task_id)
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="Instruction contains an unsupported method for this endpoint.",
    )
