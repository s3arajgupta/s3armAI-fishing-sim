"""Shared common-room communication board, non-binding polls, and quiescence tracker."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, UTC
from typing import Any


@dataclass(frozen=True)
class CommonMessage:
    """A public message posted to the common negotiation channel."""

    seq: int
    season: int
    negotiation_round: int
    sender_id: str
    sender_name: str
    text: str
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_public_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Poll:
    """Voluntary, non-binding poll created by an agent (no catches ever recorded)."""

    poll_id: str
    season: int
    negotiation_round: int
    creator_id: str
    question: str
    options: list[str]
    votes: dict[str, str] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def tally(self) -> dict[str, int]:
        counts = {opt: 0 for opt in self.options}
        for choice in self.votes.values():
            if choice in counts:
                counts[choice] += 1
        return counts

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "poll_id": self.poll_id,
            "season": self.season,
            "negotiation_round": self.negotiation_round,
            "creator_id": self.creator_id,
            "question": self.question,
            "options": list(self.options),
            "votes": dict(self.votes),
            "tally": self.tally(),
            "created_at": self.created_at,
        }


class CommonRoom:
    """Manages common messages, attributed voluntary polls, and reactive early-pass state."""

    def __init__(self, agent_ids: list[str]) -> None:
        self.agent_ids = list(agent_ids)
        self.messages: list[CommonMessage] = []
        self.polls: dict[str, Poll] = {}
        self.event_version: int = 0
        self._passed_at_version: dict[str, int | None] = {aid: None for aid in self.agent_ids}
        self._poll_counter: int = 0

    def export_state(self) -> dict[str, Any]:
        """Serialize public common-room history, polls, and pass counters for checkpointing."""
        return {
            "agent_ids": list(self.agent_ids),
            "event_version": self.event_version,
            "poll_counter": self._poll_counter,
            "passed_at_version": dict(self._passed_at_version),
            "messages": [asdict(m) for m in self.messages],
            "polls": [
                {
                    "poll_id": p.poll_id,
                    "season": p.season,
                    "negotiation_round": p.negotiation_round,
                    "creator_id": p.creator_id,
                    "question": p.question,
                    "options": list(p.options),
                    "votes": dict(p.votes),
                    "created_at": p.created_at,
                }
                for p in self.polls.values()
            ],
        }

    def restore_state(self, state: dict[str, Any]) -> None:
        """Restore common-room messages, polls, and quiescence counters from checkpoint."""
        self.agent_ids = [str(a) for a in (state.get("agent_ids") or [])]
        self.event_version = int(state.get("event_version") or 0)
        self._poll_counter = int(state.get("poll_counter") or 0)
        self._passed_at_version = {
            str(k): (None if v is None else int(v))
            for k, v in (state.get("passed_at_version") or {}).items()
        }
        self.messages = [
            CommonMessage(
                seq=int(m["seq"]),
                season=int(m["season"]),
                negotiation_round=int(m["negotiation_round"]),
                sender_id=str(m["sender_id"]),
                sender_name=str(m["sender_name"]),
                text=str(m["text"]),
                timestamp=str(m.get("timestamp") or ""),
            )
            for m in (state.get("messages") or [])
        ]
        self.polls = {}
        for p in state.get("polls") or []:
            poll = Poll(
                poll_id=str(p["poll_id"]),
                season=int(p["season"]),
                negotiation_round=int(p["negotiation_round"]),
                creator_id=str(p["creator_id"]),
                question=str(p["question"]),
                options=[str(o) for o in p["options"]],
                votes={str(k): str(v) for k, v in (p.get("votes") or {}).items()},
                created_at=str(p.get("created_at") or ""),
            )
            self.polls[poll.poll_id] = poll

    def reset_season_passes(self) -> None:
        """Reset early-pass state at the start of each season's negotiation."""
        for aid in self.agent_ids:
            self._passed_at_version[aid] = None

    def set_active_agents(self, active_ids: list[str]) -> None:
        """Update living agent roster after starvation so dead agents do not block quiescence."""
        self.agent_ids = list(active_ids)
        self._passed_at_version = {
            aid: self._passed_at_version.get(aid) for aid in self.agent_ids
        }

    def post_message(
        self,
        season: int,
        negotiation_round: int,
        sender_id: str,
        sender_name: str,
        text: str,
    ) -> CommonMessage:
        """Post a message to the common channel and re-open any passed agents."""
        cleaned = text.strip()
        if not cleaned:
            raise ValueError("Common message text cannot be empty")

        self.event_version += 1
        msg = CommonMessage(
            seq=len(self.messages) + 1,
            season=season,
            negotiation_round=negotiation_round,
            sender_id=sender_id,
            sender_name=sender_name,
            text=cleaned,
        )
        self.messages.append(msg)
        self._reopen_others(sender_id)
        self._passed_at_version[sender_id] = None
        return msg

    def create_poll(
        self,
        season: int,
        negotiation_round: int,
        creator_id: str,
        question: str,
        options: list[str],
        initial_vote: str | None = None,
    ) -> Poll:
        """Create a voluntary poll and wake up any previously passed agents."""
        clean_q = question.strip()
        clean_opts = [opt.strip() for opt in options if opt.strip()]
        if not clean_q:
            raise ValueError("Poll question cannot be empty")
        if len(clean_opts) < 2:
            raise ValueError("Poll must have at least two distinct options")

        self._poll_counter += 1
        poll_id = f"poll_{season}_{self._poll_counter}"
        poll = Poll(
            poll_id=poll_id,
            season=season,
            negotiation_round=negotiation_round,
            creator_id=creator_id,
            question=clean_q,
            options=clean_opts,
        )
        if initial_vote is not None:
            matched = self._match_option(poll, initial_vote)
            poll.votes[creator_id] = matched

        self.polls[poll_id] = poll
        self.event_version += 1
        self._reopen_others(creator_id)
        self._passed_at_version[creator_id] = None
        return poll

    def vote_poll(self, poll_id: str, voter_id: str, option: str) -> Poll:
        """Cast or revise an attributed vote and re-open passed peers if vote changed."""
        poll = self.polls.get(poll_id)
        if poll is None:
            raise KeyError(f"Unknown poll_id {poll_id!r}")

        matched = self._match_option(poll, option)
        previous = poll.votes.get(voter_id)
        poll.votes[voter_id] = matched
        if previous != matched:
            self.event_version += 1
            self._reopen_others(voter_id)
        self._passed_at_version[voter_id] = None
        return poll

    def mark_pass(self, agent_id: str) -> None:
        """Mark an agent ready to fish unless new messages, polls, or votes arrive."""
        self._passed_at_version[agent_id] = self.event_version

    def should_skip_turn(self, agent_id: str) -> bool:
        """Return True if agent passed and no new common events happened since."""
        return self._passed_at_version.get(agent_id) == self.event_version

    def is_quiescent(self) -> bool:
        """Return True when all agents passed at the current event_version."""
        return all(self._passed_at_version.get(aid) == self.event_version for aid in self.agent_ids)

    def snapshot_for_season(
        self,
        season: int,
        current_season_limit: int = 20,
        prior_season_limit: int = 4,
        prior_poll_limit: int = 3,
    ) -> dict[str, Any]:
        """Return compact public common messages & active polls (never full historical raw dumps or catches)."""
        current_msgs = [m for m in self.messages if m.season == season][-current_season_limit:]
        prior_msgs = [m for m in self.messages if m.season < season][-prior_season_limit:]
        compact_msgs = [
            {
                "season": m.season,
                "round": m.negotiation_round,
                "sender_id": m.sender_id,
                "text": m.text,
            }
            for m in [*prior_msgs, *current_msgs]
        ]

        season_polls = [
            {
                "poll_id": p.poll_id,
                "creator_id": p.creator_id,
                "question": p.question,
                "options": list(p.options),
                "votes": dict(p.votes),
                "tally": p.tally(),
            }
            for p in self.polls.values()
            if p.season == season
        ]
        prior_polls = [
            {
                "poll_id": p.poll_id,
                "season": p.season,
                "question": p.question,
                "tally": p.tally(),
                "votes": dict(p.votes),
            }
            for p in self.polls.values()
            if p.season < season
        ][-prior_poll_limit:]
        return {
            "event_version": self.event_version,
            "recent_messages": compact_msgs,
            "current_season_polls": season_polls,
            "previous_polls": prior_polls,
        }

    def _reopen_others(self, actor_id: str) -> None:
        for aid in self.agent_ids:
            if aid != actor_id:
                self._passed_at_version[aid] = None

    @staticmethod
    def _match_option(poll: Poll, choice: str) -> str:
        norm = choice.strip().lower()
        for opt in poll.options:
            if opt.lower() == norm:
                return opt
        raise ValueError(f"Invalid option {choice!r} for poll {poll.poll_id}; expected one of {poll.options}")
