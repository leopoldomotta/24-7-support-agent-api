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

## Knowledge base

`KNOWLEDGE_DIR` points to a folder containing `.md` or `.txt` files. Files are loaded in alphabetical order for each request. `MAX_KNOWLEDGE_CHARS` limits the context sent to the model. Keep only approved customer-facing information in this directory.

## API contract

`POST /service` accepts `message` and an optional `history` of up to 20 chat messages (`role`: `user` or `assistant`). It returns `answer`, `category`, `human_handoff`, and `handoff_reason`. Validation errors return 422; model service failures return 502. The health check does not call the model provider.

## Tests

```bash
pytest
```

Tests mock LiteLLM and make no external provider calls.
