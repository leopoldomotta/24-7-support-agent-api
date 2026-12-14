import hashlib
import hmac
import json
import logging
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from app.agent_service import AgentService
from app.config import Settings, get_settings
from app.knowledge_loader import KnowledgeLoadError
from app.meta_client import MetaClient
from app.schemas import ChatMessage, ServiceRequest, ServiceResponse
from app.session_store import SessionStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IncomingMessage:
    channel: str
    sender_id: str
    message_id: str
    text: str


def extract_meta_messages(payload: dict[str, Any]) -> list[IncomingMessage]:
    messages: list[IncomingMessage] = []
    event_object = payload.get("object")
    entries = payload.get("entry", [])
    if not isinstance(entries, list):
        return messages
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if event_object == "whatsapp_business_account":
            changes = entry.get("changes", [])
            if not isinstance(changes, list):
                continue
            for change in changes:
                value = change.get("value", {}) if isinstance(change, dict) else {}
                raw_messages = value.get("messages", []) if isinstance(value, dict) else []
                if not isinstance(raw_messages, list):
                    continue
                for message in raw_messages:
                    if not isinstance(message, dict) or message.get("type") != "text":
                        continue
                    sender_id = message.get("from")
                    message_id = message.get("id")
                    text_data = message.get("text", {})
                    text = text_data.get("body") if isinstance(text_data, dict) else None
                    if sender_id and message_id and isinstance(text, str) and text.strip():
                        messages.append(IncomingMessage("whatsapp", str(sender_id), str(message_id), text.strip()))
        elif event_object == "instagram":
            events = entry.get("messaging", [])
            if not isinstance(events, list):
                continue
            for event in events:
                if not isinstance(event, dict):
                    continue
                message = event.get("message", {})
                sender = event.get("sender", {})
                if not isinstance(message, dict) or not isinstance(sender, dict) or message.get("is_echo"):
                    continue
                sender_id = sender.get("id")
                message_id = message.get("mid") or message.get("id")
                text = message.get("text")
                if sender_id and message_id and isinstance(text, str) and text.strip():
                    messages.append(IncomingMessage("instagram", str(sender_id), str(message_id), text.strip()))
    return messages


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()
    application = FastAPI(title=app_settings.app_name, version="1.0.0")
    application.state.settings = app_settings
    application.state.agent_service = AgentService(app_settings)
    application.state.session_store = SessionStore(
        ttl_seconds=app_settings.session_ttl_seconds,
        max_history_messages=app_settings.max_session_history_messages,
        max_sessions=app_settings.max_sessions,
    )
    application.state.meta_client = MetaClient(app_settings)

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.post("/service", response_model=ServiceResponse)
    async def service(request: ServiceRequest) -> ServiceResponse:
        agent: AgentService = application.state.agent_service
        if not request.session_id:
            try:
                return await agent.handle_request(request)
            except KnowledgeLoadError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            except Exception as exc:
                raise HTTPException(status_code=502, detail="The AI service request failed") from exc

        async def handle(history: list[ChatMessage]) -> ServiceResponse:
            session_request = request.model_copy(update={"history": history})
            return await agent.handle_request(session_request)

        try:
            return await application.state.session_store.run(
                f"api:{request.session_id}", request.message, handle, initial_history=request.history
            )
        except KnowledgeLoadError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail="The AI service request failed") from exc

    @application.get("/webhooks/meta", response_class=PlainTextResponse)
    async def verify_meta_webhook(
        hub_mode: str | None = Query(default=None, alias="hub.mode"),
        hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
        hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
    ) -> PlainTextResponse:
        verify_token = app_settings.meta_verify_token
        if hub_mode != "subscribe" or not verify_token or not hmac.compare_digest(hub_verify_token or "", verify_token) or hub_challenge is None:
            raise HTTPException(status_code=403, detail="Webhook verification failed")
        return PlainTextResponse(hub_challenge)

    @application.post("/webhooks/meta")
    async def receive_meta_webhook(request: Request) -> dict[str, Any]:
        raw_body = await request.body()
        if app_settings.meta_app_secret:
            signature = request.headers.get("x-hub-signature-256", "")
            expected = "sha256=" + hmac.new(app_settings.meta_app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                raise HTTPException(status_code=403, detail="Webhook signature validation failed")
        try:
            payload = json.loads(raw_body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid webhook JSON") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Invalid webhook payload")
        incoming = extract_meta_messages(payload)
        for item in incoming:
            async def handle(history: list[ChatMessage], message: IncomingMessage = item) -> ServiceResponse:
                service_request = ServiceRequest(message=message.text, history=history, customer_id=message.sender_id)
                return await application.state.agent_service.handle_request(service_request)

            try:
                reply = await application.state.session_store.run(
                    f"{item.channel}:{item.sender_id}", item.text, handle
                )
                if app_settings.meta_auto_reply:
                    try:
                        await application.state.meta_client.send_reply(item.channel, item.sender_id, reply.answer)
                    except Exception as exc:
                        logger.warning(
                            "Meta outbound reply failed: channel=%s message_id=%s error_type=%s",
                            item.channel,
                            item.message_id,
                            type(exc).__name__,
                        )
            except Exception as exc:
                logger.error(
                    "Meta message processing failed: channel=%s message_id=%s error_type=%s",
                    item.channel,
                    item.message_id,
                    type(exc).__name__,
                )
        return {"status": "accepted"}

    return application


app = create_app()
