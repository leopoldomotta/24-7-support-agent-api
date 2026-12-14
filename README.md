# 24/7 Customer Support API

A modular FastAPI microservice that answers customer questions from local files, classifies requests, and flags cases that need human support. LiteLLM keeps the model provider configurable without source code changes.

## Requirements

Python 3.11 or newer.

## Install and run

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Set the provider credentials in .env or use its native environment variable.
uvicorn app.main:app --reload
```

Interactive API documentation is available at `/docs`. Check `/health` and send `POST /service` with `{"message":"What services do you offer?"}`.

## Change providers

Set `LLM_MODEL` to a LiteLLM model identifier and provide the matching API key. Examples include `openai/gpt-4o-mini`, `gemini/gemini-2.0-flash`, `anthropic/claude-3-5-sonnet-latest`, or `openai/model-name` with `LLM_API_BASE` for an OpenAI-compatible API. Provider-native variables such as `OPENAI_API_KEY`, `GEMINI_API_KEY`, and `ANTHROPIC_API_KEY` are also supported. Check LiteLLM's model documentation for current identifiers.

## Meta webhooks: WhatsApp and Instagram

Configure `META_VERIFY_TOKEN` to match the token entered in the Meta webhook settings. Set `META_ACCESS_TOKEN` for Graph API replies, `WHATSAPP_PHONE_NUMBER_ID` for WhatsApp, and optionally `META_APP_SECRET` to validate `X-Hub-Signature-256`. `META_GRAPH_VERSION` defaults to `v21.0`. Set `META_AUTO_REPLY=true` to send replies; it defaults to `false`, so local webhook tests do not require live Meta credentials.

Expose `GET /webhooks/meta` and `POST /webhooks/meta` over a public HTTPS URL, then subscribe the WhatsApp Business Account and Instagram professional account to their message events in Meta's developer settings. The GET route handles Meta's verification challenge. The POST route accepts WhatsApp and Instagram text messages; delivery statuses, read events, echoes, and non-text messages are acknowledged and ignored. Incoming messages are sent through the same LiteLLM agent and local knowledge base as `/service`.

The async `MetaClient` sends WhatsApp replies to the configured phone-number endpoint and Instagram replies to `/me/messages`. Outbound failures are logged without returning provider details or failing Meta's webhook acknowledgement. For local use, keep `META_AUTO_REPLY=false`; mock Graph API requests in tests.

## Conversation sessions and concurrency

Meta conversations use the isolated key `channel:sender_id`. Requests for the same session are serialized by an async lock; different sessions can call the model concurrently. Session history is bounded by `MAX_SESSION_HISTORY_MESSAGES` and expires after `SESSION_TTL_SECONDS`; stale sessions are cleaned up when new sessions are accessed. REST callers can opt into the same behavior by sending `session_id`; requests without it remain stateless and backward-compatible.

The in-memory session store is local to one application process. For deployments with multiple worker processes or replicas, replace it with a shared store such as Redis so each worker sees the same history and lock policy.

## Customer response language

By default, `RESPONSE_LANGUAGE=auto` detects Brazilian Portuguese from common words in the customer's message and uses English for other or ambiguous messages. Set `RESPONSE_LANGUAGE=en` or `RESPONSE_LANGUAGE=pt-BR` in `.env` to use one language for every response. Requests may also provide `response_language` as `en` or `pt-BR` to select a language per customer.

Fallback messages are kept in one place in `FALLBACK_MESSAGES` in `app/agent_service.py`. To add or change a supported language, add its translation there, extend the `response_language` options in `app/config.py` and `app/schemas.py`, and update the short language marker list used by `resolve_response_language` when automatic detection is needed.

## Knowledge base

`KNOWLEDGE_DIR` points to a folder containing `.md` or `.txt` files. Files are loaded in alphabetical order for each request. `MAX_KNOWLEDGE_CHARS` limits the context sent to the model. Keep only approved customer-facing information in this directory.

## API contract

`POST /service` accepts `message`, an optional `history` of up to 20 chat messages (`role`: `user` or `assistant`), an optional `customer_id`, `response_language` (`en` or `pt-BR`), and `session_id` for isolated conversation history. It returns `answer`, `category`, `human_handoff`, and `handoff_reason`. Validation errors return 422; model service failures return a safe handoff response. The health check does not call the model provider.

## Tests

```bash
pytest
```

Tests mock LiteLLM and make no external provider calls.
