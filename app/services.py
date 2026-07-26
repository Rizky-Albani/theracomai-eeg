from __future__ import annotations

from datetime import datetime, timezone

import numpy as np

from app.comparison import (
    compare_with_baseline,
    derive_heuristics,
    flatten_features,
)
from app.config import Settings
from app.features import extract_features, statistics
from app.models import (
    EEGChannelSample,
    EEGBaselineProfile,
    EEGBaselineRequest,
    EEGProcessingResponse,
    EEGSessionRequest,
    EEGSessionSummary,
    EEGTurnRequest,
    HeuristicProxy,
    ProcessingMetadata,
)
from app.preprocessing import EEGProcessingError, preprocess_signal
from app.repositories import InMemoryRepository


class ServiceError(RuntimeError):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class EEGService:
    def __init__(
        self, repository: InMemoryRepository, settings: Settings
    ) -> None:
        self.repository = repository
        self.settings = settings

    def _resolve_raw(self, data: EEGChannelSample) -> EEGChannelSample:
        if data.sample_ref is None:
            return data
        resolved = self.repository.get_raw(data.sample_ref)
        if resolved is None:
            raise ServiceError(
                404,
                "sample_reference_not_found",
                f"Raw EEG sample reference '{data.sample_ref}' was not found",
            )
        return resolved

    def create_baseline(
        self, request: EEGBaselineRequest
    ) -> EEGBaselineProfile:
        raw = self._resolve_raw(request.eeg)
        processed = preprocess_signal(raw, request.sample_rate_hz, self.settings)
        extracted = extract_features(processed, request.sample_rate_hz)
        version = self.repository.next_baseline_version(request.user_id)
        profile = EEGBaselineProfile(
            user_id=request.user_id,
            version=version,
            calibrated_at=request.timestamp,
            created_at=datetime.now(timezone.utc),
            sample_rate_hz=request.sample_rate_hz,
            channel_names=processed.channel_names,
            feature_statistics={
                name: statistics(values)
                for name, values in extracted.window_values.items()
            },
            channel_statistics={
                channel: {
                    name: statistics(values) for name, values in metrics.items()
                }
                for channel, metrics in extracted.channel_window_values.items()
            },
            signal_quality=processed.signal_quality,
            notes=request.notes,
        )
        self.repository.save_baseline(profile)
        if self.settings.store_raw_samples and request.eeg.sample_ref is None:
            self.repository.save_raw(
                f"baseline:{request.user_id}:{version}", request.eeg
            )
        return profile

    def process_turn(self, request: EEGTurnRequest) -> EEGProcessingResponse:
        baseline = self.repository.get_baseline(request.user_id)
        if baseline is None:
            raise ServiceError(
                404,
                "baseline_not_found",
                f"No baseline exists for user '{request.user_id}'",
            )
        rate_difference = (
            abs(request.sample_rate_hz - baseline.sample_rate_hz)
            / baseline.sample_rate_hz
        )
        if rate_difference > self.settings.sample_rate_tolerance:
            raise ServiceError(
                422,
                "baseline_sample_rate_mismatch",
                "Turn sample rate is inconsistent with the user's baseline",
            )

        raw = self._resolve_raw(request.eeg)
        processed = preprocess_signal(raw, request.sample_rate_hz, self.settings)
        extracted = extract_features(processed, request.sample_rate_hz)
        comparison = compare_with_baseline(extracted.result, baseline)
        warnings = list(processed.warnings)
        if set(processed.channel_names) != set(baseline.channel_names):
            warnings.append(
                "Turn channel names differ from the baseline; global features "
                "were compared."
            )
        if rate_difference:
            warnings.append(
                "Turn sample rate differs slightly from the baseline sample rate."
            )
        heuristics = derive_heuristics(comparison, processed.signal_quality.score)
        window_confidence = min(1.0, processed.signal_quality.windows_used / 3)
        result = EEGProcessingResponse(
            metadata=ProcessingMetadata(
                user_id=request.user_id,
                session_id=request.session_id,
                turn_id=request.turn_id,
                timestamp=request.timestamp,
                baseline_version=baseline.version,
            ),
            preprocessing_status="processed",
            signal_quality=processed.signal_quality,
            feature_summary=extracted.result,
            baseline_comparison=comparison,
            derived_heuristics=heuristics,
            warnings=warnings,
            confidence_score=processed.signal_quality.score * window_confidence,
        )
        try:
            self.repository.save_turn(result)
        except ValueError as exc:
            raise ServiceError(409, "turn_id_conflict", str(exc)) from exc
        if self.settings.store_raw_samples and request.eeg.sample_ref is None:
            self.repository.save_raw(f"turn:{request.turn_id}", request.eeg)
        return result

    def aggregate_session(
        self, request: EEGSessionRequest
    ) -> EEGSessionSummary:
        turns = self.repository.list_turns(request.user_id, request.session_id)
        if request.turn_ids is not None:
            requested = set(request.turn_ids)
            turns = [turn for turn in turns if turn.metadata.turn_id in requested]
            missing = requested - {turn.metadata.turn_id for turn in turns}
            if missing:
                raise ServiceError(
                    404,
                    "turn_not_found",
                    f"Turns not found in this session: {', '.join(sorted(missing))}",
                )
        if not turns:
            raise ServiceError(
                404,
                "session_has_no_turns",
                "No processed turns were found for this user and session",
            )
        turns.sort(key=lambda turn: turn.metadata.timestamp)
        weights = np.asarray(
            [max(turn.confidence_score, 1e-6) for turn in turns],
            dtype=np.float64,
        )

        flattened = [flatten_features(turn.feature_summary) for turn in turns]
        common_features = set.intersection(*(set(item) for item in flattened))
        feature_summary = {
            name: float(
                np.average([item[name] for item in flattened], weights=weights)
            )
            for name in sorted(common_features)
        }

        comparison_names = set.intersection(
            *(set(turn.baseline_comparison) for turn in turns)
        )
        deviation_summary = {
            name: float(
                np.average(
                    [
                        turn.baseline_comparison[name].z_score
                        for turn in turns
                    ],
                    weights=weights,
                )
            )
            for name in sorted(comparison_names)
        }

        heuristic_names = set.intersection(
            *(set(turn.derived_heuristics) for turn in turns)
        )
        heuristics = {
            name: _proxy(
                float(
                    np.average(
                        [
                            turn.derived_heuristics[name].score
                            for turn in turns
                        ],
                        weights=weights,
                    )
                )
            )
            for name in sorted(heuristic_names)
        }
        summary = EEGSessionSummary(
            user_id=request.user_id,
            session_id=request.session_id,
            generated_at=datetime.now(timezone.utc),
            turn_ids=[turn.metadata.turn_id for turn in turns],
            turn_count=len(turns),
            average_signal_quality=float(
                np.mean([turn.signal_quality.score for turn in turns])
            ),
            average_confidence_score=float(
                np.mean([turn.confidence_score for turn in turns])
            ),
            feature_summary=feature_summary,
            baseline_deviation_summary=deviation_summary,
            derived_heuristics=heuristics,
            warnings=sorted(
                {warning for turn in turns for warning in turn.warnings}
            ),
        )
        try:
            self.repository.save_session(summary)
        except ValueError as exc:
            raise ServiceError(409, "session_id_conflict", str(exc)) from exc
        return summary


def _proxy(score: float) -> HeuristicProxy:
    label = "low" if score < 0.4 else "high" if score > 0.6 else "typical"
    return HeuristicProxy(score=score, label=label)


__all__ = ["EEGProcessingError", "EEGService", "ServiceError"]
