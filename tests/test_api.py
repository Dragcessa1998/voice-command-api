import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.app.api.routes.tasks import reset_tasks
from src.app.core.config import Settings, get_settings
from src.app.main import app
from src.app.schemas.voice import InstructionPayload


class VoiceCommandApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        app.dependency_overrides[get_settings] = lambda: Settings(groq_api_key="test-key")
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        app.dependency_overrides.clear()

    def setUp(self) -> None:
        reset_tasks()

    def test_healthcheck(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_task_crud_and_incremental_ids(self) -> None:
        first = self.client.post("/tasks", json={"title": " Buy groceries "})
        second = self.client.post("/tasks", json={"title": "Call Alice", "done": True})

        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.json(), {"id": 1, "title": "Buy groceries", "done": False})
        self.assertEqual(second.json(), {"id": 2, "title": "Call Alice", "done": True})
        self.assertEqual(len(self.client.get("/tasks").json()), 2)

        replaced = self.client.put(
            "/tasks/1",
            json={"title": "Buy fruit", "done": True},
        )
        self.assertEqual(replaced.status_code, 200)
        self.assertEqual(replaced.json(), {"id": 1, "title": "Buy fruit", "done": True})

        patched = self.client.patch("/tasks/2", json={"done": False})
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json(), {"id": 2, "title": "Call Alice", "done": False})

        deleted = self.client.delete("/tasks/1")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json(), {"message": "Task 1 deleted successfully"})

        third = self.client.post("/tasks", json={"title": "Write report"})
        self.assertEqual(third.json()["id"], 3)

    def test_task_validation_and_not_found_responses(self) -> None:
        self.assertEqual(self.client.post("/tasks", json={"title": "   "}).status_code, 422)
        self.assertEqual(self.client.patch("/tasks/1", json={}).status_code, 422)
        self.assertEqual(self.client.get("/tasks/999").status_code, 405)
        self.assertEqual(self.client.put("/tasks/999", json={"title": "x", "done": False}).status_code, 404)
        self.assertEqual(self.client.patch("/tasks/999", json={"done": True}).status_code, 404)
        self.assertEqual(self.client.delete("/tasks/999").status_code, 404)

    @patch("src.app.api.routes.instruction.route_instruction_text")
    def test_instruction_returns_only_routing_json(self, mock_route) -> None:
        mock_route.return_value = InstructionPayload(
            endpoint="/tasks",
            method="POST",
            params={"title": "Buy groceries", "done": False},
        )
        response = self.client.post(
            "/instruction",
            json={"transcription": "add buy groceries to my list"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "endpoint": "/tasks",
                "method": "POST",
                "params": {"title": "Buy groceries", "done": False},
            },
        )
        mock_route.assert_called_once()

    @patch("src.app.api.routes.transcribe.route_instruction_text")
    def test_manual_transcription_routes_and_executes(self, mock_route) -> None:
        mock_route.return_value = InstructionPayload(
            endpoint="/tasks",
            method="POST",
            params={"title": "Buy groceries", "done": False},
        )
        response = self.client.post(
            "/transcribe",
            json={"transcription": "add buy groceries to my list"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["transcription"], "add buy groceries to my list")
        self.assertEqual(response.json()["result"], {"id": 1, "title": "Buy groceries", "done": False})

    @patch("src.app.api.routes.transcribe.route_instruction_text")
    def test_full_manual_voice_command_lifecycle(self, mock_route) -> None:
        instructions = [
            InstructionPayload(
                endpoint="/tasks",
                method="POST",
                params={"title": "Prepare demo", "done": False},
            ),
            InstructionPayload(endpoint="/tasks", method="GET", params={}),
            InstructionPayload(endpoint="/tasks/1", method="PATCH", params={"done": True}),
            InstructionPayload(endpoint="/tasks/1", method="DELETE", params={}),
        ]
        mock_route.side_effect = instructions

        commands = [
            "add prepare demo to my list",
            "show my tasks",
            "mark task one complete",
            "delete task one",
        ]
        responses = [
            self.client.post("/transcribe", json={"transcription": command})
            for command in commands
        ]

        self.assertTrue(all(response.status_code == 200 for response in responses))
        self.assertEqual(responses[0].json()["result"]["title"], "Prepare demo")
        self.assertEqual(len(responses[1].json()["result"]), 1)
        self.assertTrue(responses[2].json()["result"]["done"])
        self.assertEqual(responses[3].json()["result"], {"message": "Task 1 deleted successfully"})
        self.assertEqual(self.client.get("/tasks").json(), [])

    @patch("src.app.api.routes.transcribe.route_instruction_text")
    @patch("src.app.api.routes.transcribe.transcribe_audio")
    def test_audio_transcription_routes_and_executes(self, mock_transcribe, mock_route) -> None:
        mock_transcribe.return_value = "show my tasks"
        mock_route.return_value = InstructionPayload(endpoint="/tasks", method="GET", params={})
        self.client.post("/tasks", json={"title": "Existing task"})

        response = self.client.post(
            "/transcribe",
            files={"file": ("command.webm", b"audio-bytes", "audio/webm")},
            data={"language": "en"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["transcription"], "show my tasks")
        self.assertEqual(response.json()["result"], [{"id": 1, "title": "Existing task", "done": False}])
        mock_transcribe.assert_called_once()

    def test_cors_preflight_allows_frontend(self) -> None:
        response = self.client.options(
            "/tasks",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], "http://localhost:5173")


if __name__ == "__main__":
    unittest.main()
