import json
import logging
import re
import unicodedata

import litellm
from pydantic import ValidationError

from app.config import Settings
from app.knowledge_loader import load_knowledge
from app.schemas import ServiceRequest, ServiceResponse


logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a 24/7 customer support assistant. Reply clearly in the customer's language and use only the provided knowledge base. If the answer is missing, or the request involves a complaint, urgency, exception, risk, or human judgment, set human_handoff=true and explain why. Never invent prices, policies, or commitments. Classify each request as pricing, services, policies_faq, or other."""

FALLBACK_MESSAGES = {
    "en": {
        "answer": "I couldn't complete the automated response right now. I've forwarded your message to our support team, who will continue as soon as possible.",
        "handoff_reason": "Automated support is temporarily unavailable.",
        "instruction": "English",
    },
    "pt-BR": {
        "answer": "Não consegui concluir o atendimento automático agora. Encaminhei sua mensagem à nossa equipe, que dará continuidade assim que possível.",
        "handoff_reason": "O atendimento automático está temporariamente indisponível.",
        "instruction": "Brazilian Portuguese",
    },
}

PORTUGUESE_MARKERS = {
    "ajuda", "bom", "boa", "como", "gostaria", "obrigado", "obrigada", "oi",
    "ola", "onde", "preciso", "preco", "precos", "por", "favor", "quero",
    "servico", "servicos", "voce", "voces", "nao", "esta", "estou", "tenho",
    "quanto", "qual", "meu", "minha", "mais", "atendimento", "funciona",
}


def resolve_response_language(request: ServiceRequest, configured_language: str) -> str:
    if request.response_language:
        return request.response_language
    if configured_language != "auto":
        return configured_language
    words = set(re.findall(r"[\wÀ-ÿ]+", request.message.lower()))
    normalized_words = {"".join(char for char in unicodedata.normalize("NFKD", word) if not unicodedata.combining(char)) for word in words}
    return "pt-BR" if normalized_words & PORTUGUESE_MARKERS else "en"


class AgentService:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def handle_request(self, request: ServiceRequest) -> ServiceResponse:
        language = resolve_response_language(request, self.settings.response_language)
        language_data = FALLBACK_MESSAGES[language]
        knowledge = load_knowledge(self.settings.knowledge_dir, self.settings.max_knowledge_chars)
        prompt = f"KNOWLEDGE BASE:\n{knowledge}"
        language_instruction = f"Reply in {language_data['instruction']}."
        messages = [{"role": "system", "content": SYSTEM_PROMPT + " " + language_instruction + "\n\n" + prompt}]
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
        try:
            result = await litellm.acompletion(**kwargs)
        except Exception as exc:
            error_text = f"{type(exc).__name__} {exc}".lower()
            quota_terms = ("insufficient_quota", "quota", "credit", "billing", "insufficient balance", "rate limit", "rate_limit", "429", "tokens")
            failure_cause = "quota, credits, or request limit" if any(term in error_text for term in quota_terms) else "provider unavailable"
            customer_id = request.customer_id or "not provided"
            logger.error(
                "Configured LLM request failed: LLM_MODEL=%s customer_id=%s cause=%s error_type=%s",
                self.settings.llm_model,
                customer_id,
                failure_cause,
                type(exc).__name__,
            )
            return ServiceResponse(
                answer=language_data["answer"],
                category="other",
                human_handoff=True,
                handoff_reason=language_data["handoff_reason"],
                priority="high",
            )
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
