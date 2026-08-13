import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pydantic import ValidationError

from src.app.core.config import Settings
from src.app.services.groq import (
    SYSTEM_PROMPT,
    route_instruction_text,
    transcribe_audio,
    validate_instruction_payload,
)


class GroqRoutingValidationTests(unittest.TestCase):
    def test_prompt_requires_json_and_contains_no_manual_intent_matching(self) -> None:
        self.assertIn("Return exactly one valid JSON object", SYSTEM_PROMPT)
        self.assertIn('"method":"POST"', SYSTEM_PROMPT)
        self.assertNotIn('if "add"', SYSTEM_PROMPT)

    def test_normalizes_all_supported_actions(self) -> None:
        cases = [
            ({"endpoint": "/tasks", "method": "get", "params": {"ignored": True}}, {}),
            (
                {"endpoint": "/tasks/", "method": "post", "params": {"title": " New task "}},
                {"title": "New task", "done": False},
            ),
            (
                {"endpoint": "/tasks/7", "method": "PUT", "params": {"title": "Replacement", "done": True}},
                {"title": "Replacement", "done": True},
            ),
            (
                {"endpoint": "/tasks/7", "method": "PATCH", "params": {"done": True}},
                {"done": True},
            ),
            ({"endpoint": "/tasks/7", "method": "DELETE", "params": {"ignored": True}}, {}),
        ]
        for raw_payload, expected_params in cases:
            with self.subTest(raw_payload=raw_payload):
                self.assertEqual(validate_instruction_payload(raw_payload).params, expected_params)

    def test_rejects_unsupported_or_inconsistent_routes(self) -> None:
        invalid_payloads = [
            {"endpoint": "/admin", "method": "GET", "params": {}},
            {"endpoint": "/tasks", "method": "DELETE", "params": {}},
            {"endpoint": "/tasks/1", "method": "POST", "params": {"title": "x"}},
            {"endpoint": "/tasks/0", "method": "DELETE", "params": {}},
            {"endpoint": "/tasks/1", "method": "PATCH", "params": {}},
        ]
        for raw_payload in invalid_payloads:
            with self.subTest(raw_payload=raw_payload):
                with self.assertRaises((ValueError, ValidationError)):
                    validate_instruction_payload(raw_payload)

    @patch("src.app.services.groq.get_groq_client")
    def test_calls_groq_with_json_mode_and_validates_response(self, mock_get_client) -> None:
        client = Mock()
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=json.dumps(
                            {
                                "endpoint": "/tasks",
                                "method": "POST",
                                "params": {"title": "Buy groceries"},
                            }
                        )
                    )
                )
            ]
        )
        mock_get_client.return_value = client
        settings = Settings(groq_api_key="test-key")

        instruction = route_instruction_text("add buy groceries", settings)

        self.assertEqual(instruction.params, {"title": "Buy groceries", "done": False})
        request = client.chat.completions.create.call_args.kwargs
        self.assertEqual(request["response_format"], {"type": "json_object"})
        self.assertEqual(request["temperature"], 0)
        self.assertEqual(request["messages"][0]["content"], SYSTEM_PROMPT)

    @patch("src.app.services.groq.get_groq_client")
    def test_sends_audio_to_groq_transcription_api(self, mock_get_client) -> None:
        client = Mock()
        client.audio.transcriptions.create.return_value = SimpleNamespace(text=" show my tasks ")
        mock_get_client.return_value = client
        settings = Settings(groq_api_key="test-key")

        result = transcribe_audio(
            content=b"audio",
            filename="command.webm",
            content_type="audio/webm",
            language="en",
            settings=settings,
        )

        self.assertEqual(result, "show my tasks")
        request = client.audio.transcriptions.create.call_args.kwargs
        self.assertEqual(request["model"], "whisper-large-v3-turbo")
        self.assertEqual(request["file"], ("command.webm", b"audio", "audio/webm"))
        self.assertEqual(request["language"], "en")


if __name__ == "__main__":
    unittest.main()
