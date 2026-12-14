import json

import litellm
from pydantic import ValidationError

from app.config import Settings
from app.knowledge_loader import load_knowledge
from app.schemas import ServiceRequest, ServiceResponse


SYSTEM_PROMPT = """You are a 24/7 customer support assistant. Reply clearly in the customer's language and use only the provided knowledge base. If the answer is missing, or the request involves a complaint, urgency, exception, risk, or human judgment, set human_handoff=true and explain why. Never invent prices, policies, or commitments. Classify each request as pricing, services, policies_faq, or other."""


class AgentService:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def handle_request(self, request: ServiceRequest) -> ServiceResponse:
        knowledge = load_knowledge(self.settings.knowledge_dir, self.settings.max_knowledge_chars)
        prompt = f"KNOWLEDGE BASE:\n{knowledge}"
        messages = [{"role": "system", "content": SYSTEM_PROMPT + "\n\n" + prompt}]
        messages.extend(item.model_dump() for item in request.history)
        messages.append({"role": "user", "content": request.message})
        kwargs = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": self.settings.llm_temperature,
            "timeout": self.settings.llm_timeout_seconds,
            "response_format": ServiceResponse,
        }
        if self.settings.llm_api_key:
            kwargs["api_key"] = self.settings.llm_api_key
        if self.settings.llm_api_base:
            kwargs["api_base"] = self.settings.llm_api_base
        result = await litellm.acompletion(**kwargs)
        choice = result["choices"][0] if isinstance(result, dict) else result.choices[0]
        message = choice["message"] if isinstance(choice, dict) else choice.message
        content = message["content"] if isinstance(message, dict) else message.content
        if not content:
            raise ValueError("The provider returned an empty response")
        try:
            parsed = json.loads(content) if isinstance(content, str) else content
            return ServiceResponse.model_validate(parsed)
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            raise ValueError("The provider returned an invalid response format") from exc
