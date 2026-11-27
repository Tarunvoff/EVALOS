from __future__ import annotations

import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: str
    content: str
    name: str | None = None


class ChatCompletionRequest(BaseModel):
    model: str
    messages: list[ChatMessage]
    stream: bool = False
    temperature: float | None = 1.0
    top_p: float | None = 1.0
    n: int | None = 1
    max_tokens: int | None = None
    presence_penalty: float | None = 0.0
    frequency_penalty: float | None = 0.0
    user: str | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any | None = None

    # EvalOS reliability parameters (can be passed directly or in extra_body)
    optimize_for: list[str] = Field(default_factory=lambda: ["accuracy", "clarity"])
    domain: str | None = None
    retrieved_documents: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] | None = None
    claim_map: dict[str, str] | None = None
    claim_dependencies: list[dict[str, Any]] | None = None
    agent_trace: dict[str, Any] | None = None
    repair_strategy: str | None = None
    max_repairs: int | None = None


class ChatResponseMessage(BaseModel):
    role: str = "assistant"
    content: str


class ChatCompletionChoice(BaseModel):
    index: int = 0
    message: ChatResponseMessage
    finish_reason: str = "stop"


class CompletionUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class EvalOSReliabilityMetadata(BaseModel):
    repairs: int = 0
    quality_score: float = 0.0
    rollback_count: int = 0
    grounding_score: float = 0.0
    citation_accuracy: float = 0.0
    invariants_verified: bool = True
    trace_id: str | None = None


class ChatCompletionResponse(BaseModel):
    id: str = Field(default_factory=lambda: f"chatcmpl-{uuid.uuid4().hex[:12]}")
    object: Literal["chat.completion"] = "chat.completion"
    created: int = Field(default_factory=lambda: int(time.time()))
    model: str
    choices: list[ChatCompletionChoice]
    usage: CompletionUsage
    evalos: EvalOSReliabilityMetadata | None = None


class ChatCompletionChunkDelta(BaseModel):
    role: str | None = None
    content: str | None = None


class ChatCompletionChunkChoice(BaseModel):
    index: int = 0
    delta: ChatCompletionChunkDelta
    finish_reason: str | None = None


class ChatCompletionChunk(BaseModel):
    id: str = Field(default_factory=lambda: f"chatcmpl-{uuid.uuid4().hex[:12]}")
    object: Literal["chat.completion.chunk"] = "chat.completion.chunk"
    created: int = Field(default_factory=lambda: int(time.time()))
    model: str
    choices: list[ChatCompletionChunkChoice]


class ModelCard(BaseModel):
    id: str
    object: Literal["model"] = "model"
    created: int = Field(default_factory=lambda: int(time.time()))
    owned_by: str = "evalos"


class ModelListResponse(BaseModel):
    object: Literal["list"] = "list"
    data: list[ModelCard]
