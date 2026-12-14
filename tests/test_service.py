import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.agent_service import AgentService
from app.config import Settings
from app.knowledge_loader import KnowledgeLoadError, load_knowledge
from app.main import app
from app.schemas import ServiceRequest


@pytest.fixture
def knowledge_dir(tmp_path: Path) -> Path:
    (tmp_path / "info.md").write_text("Plans start at $50.", encoding="utf-8")
    return tmp_path


def test_load_knowledge_reads_files_in_order(knowledge_dir: Path) -> None:
    (knowledge_dir / "a.txt").write_text("FAQ", encoding="utf-8")
    result = load_knowledge(knowledge_dir)
    assert result.index("## a") < result.index("## info")
    assert "Plans start at $50." in result


def test_load_knowledge_rejects_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(KnowledgeLoadError):
        load_knowledge(tmp_path / "missing")


@pytest.mark.asyncio
async def test_agent_service_returns_structured_response(knowledge_dir: Path) -> None:
    payload = {"answer": "The basic plan costs $50.", "category": "pricing", "human_handoff": False, "handoff_reason": None}
    completion = AsyncMock(return_value={"choices": [{"message": {"content": json.dumps(payload)}}]})
    service = AgentService(Settings(knowledge_dir=knowledge_dir))
    with patch("app.agent_service.litellm.acompletion", completion):
        result = await service.handle_request(ServiceRequest(message="How much does it cost?"))
    assert result.answer == payload["answer"]
    assert result.human_handoff is False
    assert completion.await_args.kwargs["model"] == "openai/gpt-4o-mini"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [RuntimeError("insufficient_quota: 429 tokens depleted"), RuntimeError("provider temporarily unavailable")],
)
async def test_provider_failure_hands_off_without_exposing_technical_details(knowledge_dir: Path, error: Exception, caplog: pytest.LogCaptureFixture) -> None:
    completion = AsyncMock(side_effect=error)
    service = AgentService(Settings(knowledge_dir=knowledge_dir, llm_model="openai/test-model"))
    request = ServiceRequest(message="I need help", customer_id="user-123")

    with patch("app.agent_service.litellm.acompletion", completion):
        result = await service.handle_request(request)

    assert result.human_handoff is True
    assert result.category == "other"
    assert result.handoff_reason
    assert result.priority == "high"
    assert "technical" not in result.answer.lower()
    assert "tokens" not in result.answer.lower()
    assert "quota" not in result.answer.lower()
    assert "429" not in result.answer
    assert "API key" not in result.answer
    assert "user-123" in caplog.text
    assert "openai/test-model" in caplog.text
    assert "ERROR" in caplog.text
    assert "customer_id=user-123" in caplog.text


def test_health_endpoint() -> None:
    assert TestClient(app).get("/health").json() == {"status": "ok"}


def test_service_endpoint_with_mock() -> None:
    payload = {"answer": "I will forward this to our team.", "category": "other", "human_handoff": True, "handoff_reason": "Request is outside the knowledge base"}
    completion = AsyncMock(return_value={"choices": [{"message": {"content": json.dumps(payload)}}]})
    with patch("app.agent_service.litellm.acompletion", completion):
        response = TestClient(app).post("/service", json={"message": "I want to speak to a person"})
    assert response.status_code == 200
    assert response.json()["human_handoff"] is True


def test_service_endpoint_validates_request() -> None:
    response = TestClient(app).post("/service", json={"message": ""})
    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("message", "expected_text"),
    [
        ("Preciso de ajuda com meu serviço", "Encaminhei sua mensagem"),
        ("Você poderia me ajudar?", "Encaminhei sua mensagem"),
        ("I need help with my service", "I've forwarded your message"),
    ],
)
async def test_provider_failure_uses_customer_language(knowledge_dir: Path, message: str, expected_text: str) -> None:
    completion = AsyncMock(side_effect=RuntimeError("provider unavailable"))
    service = AgentService(Settings(knowledge_dir=knowledge_dir))
    with patch("app.agent_service.litellm.acompletion", completion):
        result = await service.handle_request(ServiceRequest(message=message))
    assert expected_text in result.answer
    assert result.handoff_reason


@pytest.mark.asyncio
async def test_configured_response_language_overrides_detection(knowledge_dir: Path) -> None:
    completion = AsyncMock(side_effect=RuntimeError("provider unavailable"))
    service = AgentService(Settings(knowledge_dir=knowledge_dir, response_language="en"))
    with patch("app.agent_service.litellm.acompletion", completion):
        result = await service.handle_request(ServiceRequest(message="Preciso de ajuda"))
    assert "I've forwarded your message" in result.answer
