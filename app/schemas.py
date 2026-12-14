from enum import StrEnum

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


class ServiceResponse(BaseModel):
    answer: str
    category: Category
    human_handoff: bool
    handoff_reason: str | None = None
