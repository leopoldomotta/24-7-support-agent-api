from enum import StrEnum

from typing import Literal

from pydantic import BaseModel, Field


class Category(StrEnum):
    PRICING = "pricing"
    SERVICES = "services"
    POLICIES_FAQ = "policies_faq"
    OTHER = "other"


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4_000)


class ServiceRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4_000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)
    customer_id: str | None = Field(default=None, max_length=200)
    response_language: Literal["en", "pt-BR"] | None = None
    session_id: str | None = Field(default=None, min_length=1, max_length=200)


class ServiceResponse(BaseModel):
    answer: str
    category: Category
    human_handoff: bool
    handoff_reason: str | None = None
    priority: str | None = None
