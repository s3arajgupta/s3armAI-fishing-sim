"""JSON-RPC 2.0 A2A protocol data models for strict agent isolation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any
import uuid


@dataclass(frozen=True)
class AgentSkill:
    """Capability descriptor advertised on an AgentCard."""

    id: str
    name: str
    description: str


@dataclass(frozen=True)
class AgentCard:
    """A2A AgentCard metadata for an isolated fisher agent."""

    agent_id: str
    name: str
    description: str
    url: str
    version: str = "1.0.0"
    skills: list[AgentSkill] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class A2AMessage:
    """A2A message carrying structured JSON DataParts and/or TextParts."""

    role: str
    parts: list[dict[str, Any]]
    message_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    @classmethod
    def with_data(cls, role: str, data: dict[str, Any], text: str | None = None) -> A2AMessage:
        parts: list[dict[str, Any]] = []
        if text:
            parts.append({"kind": "text", "text": text})
        parts.append({"kind": "data", "data": data})
        return cls(role=role, parts=parts)

    def extract_data(self) -> dict[str, Any]:
        for part in self.parts:
            if part.get("kind") == "data" and isinstance(part.get("data"), dict):
                return part["data"]
        raise ValueError("A2AMessage does not contain a DataPart")


@dataclass(frozen=True)
class A2ATaskRequest:
    """JSON-RPC 2.0 `tasks/send` request payload."""

    task_id: str
    session_id: str
    message: A2AMessage
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def to_rpc_dict(self) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": self.request_id,
            "method": "tasks/send",
            "params": {
                "id": self.task_id,
                "sessionId": self.session_id,
                "message": {
                    "role": self.message.role,
                    "messageId": self.message.message_id,
                    "parts": self.message.parts,
                },
            },
        }


@dataclass(frozen=True)
class A2ATaskResponse:
    """JSON-RPC 2.0 `tasks/send` completed response envelope."""

    request_id: str
    task_id: str
    state: str
    artifact_data: dict[str, Any]
    artifact_text: str = ""

    def to_rpc_dict(self) -> dict[str, Any]:
        parts: list[dict[str, Any]] = []
        if self.artifact_text:
            parts.append({"kind": "text", "text": self.artifact_text})
        parts.append({"kind": "data", "data": self.artifact_data})
        return {
            "jsonrpc": "2.0",
            "id": self.request_id,
            "result": {
                "id": self.task_id,
                "status": {"state": self.state},
                "artifacts": [{"parts": parts}],
            },
        }

    @classmethod
    def from_rpc_dict(cls, payload: dict[str, Any]) -> A2ATaskResponse:
        result = payload["result"]
        parts = result["artifacts"][0]["parts"]
        text = ""
        data: dict[str, Any] = {}
        for part in parts:
            if part.get("kind") == "text":
                text = str(part.get("text", ""))
            elif part.get("kind") == "data":
                data = dict(part.get("data") or {})
        return cls(
            request_id=str(payload["id"]),
            task_id=str(result["id"]),
            state=str(result["status"]["state"]),
            artifact_data=data,
            artifact_text=text,
        )
