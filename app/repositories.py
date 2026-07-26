from __future__ import annotations

from collections import defaultdict
from threading import RLock

from app.models import (
    EEGChannelSample,
    EEGBaselineProfile,
    EEGProcessingResponse,
    EEGSessionSummary,
)


class InMemoryRepository:
    # ponytail: process-local storage; replace this class when persistence or
    # multiple workers are required.
    def __init__(self) -> None:
        self._baselines: dict[str, list[EEGBaselineProfile]] = defaultdict(list)
        self._turns: dict[str, EEGProcessingResponse] = {}
        self._sessions: dict[str, EEGSessionSummary] = {}
        self._raw_samples: dict[str, EEGChannelSample] = {}
        self._lock = RLock()

    def next_baseline_version(self, user_id: str) -> int:
        with self._lock:
            return len(self._baselines[user_id]) + 1

    def save_baseline(self, profile: EEGBaselineProfile) -> None:
        with self._lock:
            self._baselines[profile.user_id].append(profile)

    def get_baseline(
        self, user_id: str, version: int | None = None
    ) -> EEGBaselineProfile | None:
        with self._lock:
            profiles = self._baselines.get(user_id, [])
            if not profiles:
                return None
            if version is None:
                return profiles[-1]
            return next((item for item in profiles if item.version == version), None)

    def save_turn(self, result: EEGProcessingResponse) -> None:
        with self._lock:
            existing = self._turns.get(result.metadata.turn_id)
            if existing and (
                existing.metadata.user_id != result.metadata.user_id
                or existing.metadata.session_id != result.metadata.session_id
            ):
                raise ValueError("turn_id already belongs to another user or session")
            self._turns[result.metadata.turn_id] = result

    def get_turn(self, turn_id: str) -> EEGProcessingResponse | None:
        with self._lock:
            return self._turns.get(turn_id)

    def list_turns(
        self, user_id: str, session_id: str
    ) -> list[EEGProcessingResponse]:
        with self._lock:
            return [
                turn
                for turn in self._turns.values()
                if turn.metadata.user_id == user_id
                and turn.metadata.session_id == session_id
            ]

    def save_session(self, summary: EEGSessionSummary) -> None:
        with self._lock:
            existing = self._sessions.get(summary.session_id)
            if existing and existing.user_id != summary.user_id:
                raise ValueError("session_id already belongs to another user")
            self._sessions[summary.session_id] = summary

    def get_session(self, session_id: str) -> EEGSessionSummary | None:
        with self._lock:
            return self._sessions.get(session_id)

    def save_raw(self, reference: str, data: EEGChannelSample) -> None:
        with self._lock:
            self._raw_samples[reference] = data

    def get_raw(self, reference: str) -> EEGChannelSample | None:
        with self._lock:
            return self._raw_samples.get(reference)

    def clear(self) -> None:
        with self._lock:
            self._baselines.clear()
            self._turns.clear()
            self._sessions.clear()
            self._raw_samples.clear()
