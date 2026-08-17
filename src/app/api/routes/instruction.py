from fastapi import APIRouter, Depends

from src.app.core.config import Settings, get_settings
from src.app.schemas.voice import InstructionPayload, InstructionRequest
from src.app.services.groq import route_instruction_text

router = APIRouter(tags=["instruction"])


@router.post("/instruction", response_model=InstructionPayload)
def route_instruction(
    payload: InstructionRequest,
    settings: Settings = Depends(get_settings),
) -> InstructionPayload:
    return route_instruction_text(payload.transcription, settings)
