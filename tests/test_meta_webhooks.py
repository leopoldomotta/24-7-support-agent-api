import asyncio
import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.meta_client import MetaClient
from app.schemas import ServiceResponse
from app.session_store import SessionStore


@pytest.fixture
def configured_app():
    settings = Settings(
        meta_verify_token="verify-me",
        meta_access_token="test-access-token",
        whatsapp_phone_number_id="phone-123",
        meta_auto_reply=True,
    )
    return create_app(settings)


def test_meta_webhook_verification_accepts_matching_token() -> None:
    client = TestClient(create_app(Settings(meta_verify_token="verify-me")))
    response = client.get(
        "/webhooks/meta",
        params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "challenge-123"},
    )
    assert response.status_code == 200
    assert response.text == "challenge-123"


def test_meta_webhook_verification_rejects_invalid_token() -> None:
    client = TestClient(create_app(Settings(meta_verify_token="verify-me")))
    response = client.get(
        "/webhooks/meta",
        params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "challenge-123"},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("channel", "payload", "expected_url", "expected_body"),
    [
        (
            "whatsapp",
            {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"messages": [{"from": "15550001", "id": "wamid-1", "type": "text", "text": {"body": "I need pricing help"}}], "statuses": []}}]}]},
            "https://graph.facebook.com/v21.0/phone-123/messages",
            {"messaging_product": "whatsapp", "recipient_type": "individual", "to": "15550001", "type": "text", "text": {"body": "Reply: I need pricing help"}},
        ),
        (
            "instagram",
            {"object": "instagram", "entry": [{"messaging": [{"sender": {"id": "ig-user-1"}, "message": {"mid": "ig-mid-1", "text": "I need pricing help"}}]}]},
            "https://graph.facebook.com/v21.0/me/messages",
            {"recipient": {"id": "ig-user-1"}, "message": {"text": "Reply: I need pricing help"}},
        ),
    ],
)
async def test_meta_text_event_calls_llm_and_dispatches_reply(channel, payload, expected_url, expected_body) -> None:
    requests = []

    async def transport_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"message_id": "out-1"})

    settings = Settings(
        knowledge_dir=__import__("pathlib").Path("knowledge_base"),
        meta_verify_token="verify-me",
        meta_access_token="test-access-token",
        whatsapp_phone_number_id="phone-123",
        meta_auto_reply=True,
    )
    application = create_app(settings)
    meta_http = httpx.AsyncClient(transport=httpx.MockTransport(transport_handler))
    application.state.meta_client = MetaClient(settings, client=meta_http)
    llm_result = {
        "choices": [{"message": {"content": json.dumps({
            "answer": "Reply: I need pricing help",
            "category": "pricing",
            "human_handoff": False,
            "handoff_reason": None,
        })}}]
    }
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test") as client:
        with patch("app.agent_service.litellm.acompletion", new=AsyncMock(return_value=llm_result)) as completion:
            response = await client.post("/webhooks/meta", json=payload)
    await meta_http.aclose()

    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}
    assert completion.await_count == 1
    assert requests[0].url == expected_url
    assert json.loads(requests[0].content) == expected_body
    assert requests[0].headers["authorization"] == "Bearer test-access-token"
    call = completion.await_args.kwargs
    assert call["messages"][-1] == {"role": "user", "content": "I need pricing help"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"statuses": [{"id": "wamid-status", "status": "delivered"}]}}]}]},
        {"object": "instagram", "entry": [{"messaging": [{"sender": {"id": "page"}, "message": {"mid": "echo-1", "text": "Echo", "is_echo": True}}]}]},
        {"object": "instagram", "entry": [{"messaging": [{"sender": {"id": "user"}, "read": {"mid": "read-1"}}]}]},
        {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"messages": [{"from": "15550001", "id": "image-1", "type": "image", "image": {"id": "media-1"}}]}}]}]},
        {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"messages": [{"from": "15550001", "id": "bad-text-1", "type": "text", "text": "malformed"}]}}]}]},
    ],
)
async def test_non_text_status_and_echo_events_are_ignored(configured_app, payload) -> None:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=configured_app), base_url="http://test") as client:
        with patch("app.agent_service.litellm.acompletion", new=AsyncMock()) as completion:
            response = await client.post("/webhooks/meta", json=payload)
    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}
    completion.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_meta_signature_is_rejected() -> None:
    application = create_app(Settings(meta_app_secret="app-secret"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test") as client:
        response = await client.post("/webhooks/meta", json={"object": "instagram", "entry": []}, headers={"X-Hub-Signature-256": "sha256=bad"})
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_outbound_failure_does_not_fail_webhook(configured_app, caplog) -> None:
    configured_app.state.agent_service.handle_request = AsyncMock(
        return_value=ServiceResponse(answer="Safe reply", category="other", human_handoff=False)
    )
    configured_app.state.meta_client.send_reply = AsyncMock(side_effect=httpx.HTTPError("secret provider detail"))
    payload = {"object": "instagram", "entry": [{"messaging": [{"sender": {"id": "ig-user"}, "message": {"mid": "ig-1", "text": "Hello"}}]}]}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=configured_app), base_url="http://test") as client:
        response = await client.post("/webhooks/meta", json=payload)
    assert response.status_code == 200
    assert response.json() == {"status": "accepted"}
    assert "secret provider detail" not in caplog.text


@pytest.mark.asyncio
async def test_session_store_isolates_concurrent_users_and_preserves_history() -> None:
    from pathlib import Path

    from app.agent_service import AgentService
    from app.config import Settings
    from app.schemas import ServiceRequest

    active = 0
    maximum_active = 0

    async def fake_completion(**kwargs):
        nonlocal active, maximum_active
        active += 1
        maximum_active = max(maximum_active, active)
        await asyncio.sleep(0.01)
        user_messages = [item["content"] for item in kwargs["messages"] if item["role"] == "user"]
        prior = user_messages[-2] if len(user_messages) > 1 else "none"
        answer = f"prior:{prior};current:{user_messages[-1]}"
        active -= 1
        return {"choices": [{"message": {"content": json.dumps({
            "answer": answer,
            "category": "other",
            "human_handoff": False,
            "handoff_reason": None,
        })}}]}

    service = AgentService(Settings(knowledge_dir=Path("knowledge_base")))
    store = SessionStore()

    async def send(channel: str, sender: str, message: str):
        async def handle(history):
            return await service.handle_request(ServiceRequest(message=message, history=history))
        return await store.run(f"{channel}:{sender}", message, handle)

    with patch("app.agent_service.litellm.acompletion", new=fake_completion):
        await asyncio.gather(
            send("whatsapp", "user-a", "alpha private marker"),
            send("instagram", "user-b", "beta private marker"),
        )
        alpha, beta = await asyncio.gather(
            send("whatsapp", "user-a", "alpha follow-up"),
            send("instagram", "user-b", "beta follow-up"),
        )

    assert maximum_active > 1
    assert "alpha private marker" in alpha.answer
    assert "beta private marker" not in alpha.answer
    assert "beta private marker" in beta.answer
    assert "alpha private marker" not in beta.answer


@pytest.mark.asyncio
async def test_same_session_messages_are_processed_sequentially() -> None:
    store = SessionStore()
    seen_history = []

    async def handler_for(message: str):
        async def handle(history):
            seen_history.append((message, [item.content for item in history]))
            await asyncio.sleep(0.01)
            return ServiceResponse(answer=f"reply to {message}", category="other", human_handoff=False)
        return await store.run("whatsapp:same-user", message, handle)

    await asyncio.gather(handler_for("first message"), handler_for("second message"))
    assert seen_history[0] == ("first message", [])
    assert seen_history[1][0] == "second message"
    assert "first message" in seen_history[1][1]



@pytest.mark.asyncio
async def test_rest_session_id_keeps_history_isolated() -> None:
    from pathlib import Path

    application = create_app(Settings(knowledge_dir=Path("knowledge_base")))

    async def fake_completion(**kwargs):
        user_messages = [item["content"] for item in kwargs["messages"] if item["role"] == "user"]
        previous = user_messages[-2] if len(user_messages) > 1 else "none"
        answer = f"previous:{previous};current:{user_messages[-1]}"
        return {"choices": [{"message": {"content": json.dumps({
            "answer": answer,
            "category": "other",
            "human_handoff": False,
            "handoff_reason": None,
        })}}]}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test") as client:
        with patch("app.agent_service.litellm.acompletion", new=fake_completion):
            await client.post("/service", json={"message": "private A", "session_id": "session-a"})
            await client.post("/service", json={"message": "private B", "session_id": "session-b"})
            response_a = await client.post("/service", json={"message": "follow-up A", "session_id": "session-a"})
            response_b = await client.post("/service", json={"message": "follow-up B", "session_id": "session-b"})

    assert "private A" in response_a.json()["answer"]
    assert "private B" not in response_a.json()["answer"]
    assert "private B" in response_b.json()["answer"]
    assert "private A" not in response_b.json()["answer"]
