"""In-process A2A transport enforcing serialized boundary isolation, privacy firewall, and wire logging."""

from __future__ import annotations

from datetime import datetime, UTC
import json
from typing import Any, Protocol
from collections.abc import Callable
import uuid

from fishing_sim.a2a.models import A2AMessage, A2ATaskRequest, A2ATaskResponse, AgentCard


FORBIDDEN_OUTBOUND_KEYS = frozenset(
    {
        "raw_thinking",
        "belief",
        "memory_note",
        "private_history",
        "requested",
        "actual",
    }
)


class A2APrivacyViolationError(RuntimeError):
    """Raised when an outbound A2A request payload contains forbidden private agent state."""


class AgentEndpoint(Protocol):
    """Protocol implemented by isolated A2A fisher agents."""

    @property
    def agent_id(self) -> str: ...

    def get_agent_card(self) -> AgentCard: ...

    async def handle_task(self, rpc_request: dict[str, Any]) -> dict[str, Any]: ...


WireObserver = Callable[[dict[str, Any]], None]


def _find_forbidden_key(obj: Any, forbidden: frozenset[str], path: str = "") -> str | None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_str = str(k)
            cur = f"{path}.{key_str}" if path else key_str
            if key_str in forbidden:
                return cur
            found = _find_forbidden_key(v, forbidden, cur)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found = _find_forbidden_key(item, forbidden, f"{path}[{idx}]")
            if found is not None:
                return found
    return None


def _compact_envelope(direction: str, envelope: dict[str, Any]) -> dict[str, Any]:
    """Strip repetitive public message history from wire logs while preserving task/action provenance."""
    if direction == "request":
        params = envelope.get("params") or {}
        parts = (params.get("message") or {}).get("parts") or []
        data = parts[-1].get("data") if parts and isinstance(parts[-1], dict) else {}
        summary = {
            k: v
            for k, v in (data.items() if isinstance(data, dict) else [])
            if k not in {"recent_messages", "current_season_polls", "previous_polls"}
        }
        if isinstance(data, dict):
            summary["recent_messages_count"] = len(data.get("recent_messages") or [])
            summary["current_season_polls_count"] = len(data.get("current_season_polls") or [])
            summary["previous_polls_count"] = len(data.get("previous_polls") or [])
        return {
            "jsonrpc": envelope.get("jsonrpc", "2.0"),
            "id": envelope.get("id"),
            "method": envelope.get("method"),
            "task_id": params.get("id"),
            "data_summary": summary,
        }
    return envelope


class InProcessA2ATransport:
    """A2A message transport that isolates agents behind JSON-serialized RPC boundaries."""

    def __init__(
        self,
        wire_observer: WireObserver | None = None,
        *,
        wire_log_mode: str = "full",
        enforce_privacy_guard: bool = True,
        forbidden_outbound_keys: frozenset[str] = FORBIDDEN_OUTBOUND_KEYS,
    ) -> None:
        if wire_log_mode not in {"full", "compact", "off"}:
            raise ValueError(f"Unsupported wire_log_mode {wire_log_mode!r}; expected 'full', 'compact', or 'off'")
        self._endpoints: dict[str, AgentEndpoint] = {}
        self._wire_observer = wire_observer
        self._wire_log_mode = wire_log_mode
        self._enforce_privacy_guard = enforce_privacy_guard
        self._forbidden_outbound_keys = forbidden_outbound_keys

    def register(self, endpoint: AgentEndpoint) -> None:
        if endpoint.agent_id in self._endpoints:
            raise ValueError(f"Agent {endpoint.agent_id!r} is already registered")
        self._endpoints[endpoint.agent_id] = endpoint

    def list_agent_cards(self) -> dict[str, AgentCard]:
        return {agent_id: ep.get_agent_card() for agent_id, ep in self._endpoints.items()}

    async def send_task(
        self,
        recipient_id: str,
        session_id: str,
        data: dict[str, Any],
        text: str | None = None,
        task_id: str | None = None,
    ) -> A2ATaskResponse:
        """Send an isolated A2A `tasks/send` envelope and return the parsed response."""
        endpoint = self._endpoints.get(recipient_id)
        if endpoint is None:
            raise KeyError(f"No A2A endpoint registered for {recipient_id!r}")

        if self._enforce_privacy_guard:
            violation = _find_forbidden_key(data, self._forbidden_outbound_keys)
            if violation is not None:
                raise A2APrivacyViolationError(
                    f"Privacy violation blocked: outbound A2A payload to {recipient_id!r} contained forbidden key {violation!r}"
                )

        request = A2ATaskRequest(
            task_id=task_id or f"task_{uuid.uuid4().hex[:10]}",
            session_id=session_id,
            message=A2AMessage.with_data(role="user", data=data, text=text),
        )
        # Round-trip JSON serialization guarantees zero shared mutable object references.
        serialized_req = json.loads(json.dumps(request.to_rpc_dict()))
        self._emit_wire("request", recipient_id, serialized_req)

        raw_response = await endpoint.handle_task(serialized_req)
        serialized_resp = json.loads(json.dumps(raw_response))
        self._emit_wire("response", recipient_id, serialized_resp)

        return A2ATaskResponse.from_rpc_dict(serialized_resp)

    def _emit_wire(self, direction: str, agent_id: str, envelope: dict[str, Any]) -> None:
        if self._wire_observer is None or self._wire_log_mode == "off":
            return
        logged_env = _compact_envelope(direction, envelope) if self._wire_log_mode == "compact" else envelope
        self._wire_observer(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "direction": direction,
                "agent_id": agent_id,
                "envelope": logged_env,
            }
        )
