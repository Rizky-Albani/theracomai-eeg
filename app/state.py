from __future__ import annotations

from enum import StrEnum


class AcquisitionState(StrEnum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    STREAMING = "streaming"
    TRIAL_PREPARING = "trial_preparing"
    TRIAL_RUNNING = "trial_running"
    TRIAL_STOPPING = "trial_stopping"
    TRIAL_COMPLETED = "trial_completed"
    ERROR = "error"


TRANSITIONS = {
    AcquisitionState.DISCONNECTED: {AcquisitionState.CONNECTING},
    AcquisitionState.CONNECTING: {AcquisitionState.CONNECTED, AcquisitionState.ERROR, AcquisitionState.DISCONNECTED},
    AcquisitionState.CONNECTED: {AcquisitionState.STREAMING, AcquisitionState.DISCONNECTED, AcquisitionState.ERROR},
    AcquisitionState.STREAMING: {AcquisitionState.TRIAL_PREPARING, AcquisitionState.DISCONNECTED, AcquisitionState.ERROR},
    AcquisitionState.TRIAL_PREPARING: {AcquisitionState.TRIAL_RUNNING, AcquisitionState.STREAMING, AcquisitionState.ERROR},
    AcquisitionState.TRIAL_RUNNING: {AcquisitionState.TRIAL_STOPPING, AcquisitionState.ERROR},
    AcquisitionState.TRIAL_STOPPING: {AcquisitionState.TRIAL_COMPLETED, AcquisitionState.ERROR},
    AcquisitionState.TRIAL_COMPLETED: {AcquisitionState.STREAMING, AcquisitionState.DISCONNECTED},
    AcquisitionState.ERROR: {AcquisitionState.DISCONNECTED},
}


class InvalidStateTransition(RuntimeError):
    pass


class AcquisitionStateMachine:
    def __init__(self) -> None:
        self.state = AcquisitionState.DISCONNECTED

    def transition(self, target: AcquisitionState) -> AcquisitionState:
        if target not in TRANSITIONS[self.state]:
            raise InvalidStateTransition(f"Cannot transition from {self.state} to {target}")
        self.state = target
        return self.state
