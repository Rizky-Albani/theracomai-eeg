from __future__ import annotations

from app.laboratory import ExperimentProtocol, ProtocolPhase


def _phase(
    phase_id: str,
    label: str,
    duration: float | None,
    instruction: str,
    expected_artifact: str | None = None,
    **metadata: object,
) -> ProtocolPhase:
    return ProtocolPhase(
        phase_id=phase_id,
        label=label,
        duration_seconds=duration,
        instruction=instruction,
        expected_artifact=expected_artifact,
        task_metadata=metadata,
    )


def _protocol(
    protocol_id: str,
    name: str,
    description: str,
    category: str,
    phases: list[ProtocolPhase],
    manual_stop: bool = False,
) -> ExperimentProtocol:
    return ExperimentProtocol(
        protocol_id=protocol_id,
        name=name,
        description=description,
        version="1.0.0",
        category=category,
        phases=phases,
        manual_stop=manual_stop,
    )


BUILTIN_PROTOCOLS = {
    item.protocol_id: item
    for item in [
        _protocol(
            "free-recording-v1", "Free recording", "Unstructured local capture.",
            "free_recording",
            [_phase("recording", "Rekaman bebas", None, "Rekam kondisi eksperimen dan tambahkan marker bila diperlukan.")],
            manual_stop=True,
        ),
        _protocol(
            "device-validation-v1", "Device validation", "Transport and signal-integrity validation.",
            "technical_validation",
            [_phase("prepare", "Persiapan", 10, "Duduk diam dan pastikan sensor terpasang."), _phase("still", "Diam", 30, "Tetap diam, mata terbuka, dan jangan berbicara.")],
        ),
        _protocol(
            "eyes-open-closed-v1", "Eyes open / eyes closed repeated", "Repeated experimental alpha-reactivity sanity check.",
            "physiological_sanity",
            [_phase("prepare", "Persiapan", 10, "Duduk diam dan tatap titik netral.")] + [
                _phase(f"{kind}_{index}", "Mata terbuka" if kind == "eyes_open" else "Mata tertutup", 30,
                       "Tatap titik dan jangan bergerak." if kind == "eyes_open" else "Tutup mata, tetap sadar, dan jangan bergerak.")
                for index in range(1, 4) for kind in ("eyes_open", "eyes_closed")
            ],
        ),
        _protocol(
            "artifact-characterization-v1", "Artifact characterization", "Explicitly labelled artifact examples; detector remains unvalidated.",
            "artifact_characterization",
            [
                _phase("clean", "Diam", 20, "Diam, mata terbuka, jangan berbicara.", "clean"),
                _phase("blink_normal", "Kedip normal", 15, "Berkedip normal beberapa kali.", "ocular"),
                _phase("blink_strong", "Kedip kuat", 15, "Berkedip kuat sesuai instruksi.", "ocular"),
                _phase("eyes_lr", "Gerakan mata", 15, "Gerakkan mata kiri-kanan tanpa menggerakkan kepala.", "ocular"),
                _phase("jaw", "Rahang dikatup", 15, "Katupkan rahang secara berkala.", "muscle_or_jaw"),
                _phase("chewing", "Mengunyah", 15, "Gerakkan rahang seperti mengunyah tanpa makanan.", "muscle_or_jaw"),
                _phase("swallow", "Menelan", 15, "Menelan secara normal beberapa kali.", "muscle_or_jaw"),
                _phase("turn_head", "Menoleh", 15, "Menoleh perlahan kiri dan kanan.", "head_motion"),
                _phase("nod", "Mengangguk", 15, "Mengangguk perlahan.", "head_motion"),
                _phase("speaking", "Berbicara", 20, "Baca kalimat di layar dengan suara normal.", "muscle_or_jaw"),
                _phase("silent_reading", "Membaca dalam hati", 20, "Baca kalimat tanpa bersuara.", "clean"),
                _phase("frown", "Mengernyit", 15, "Kerutkan dahi secara berkala.", "muscle_or_jaw"),
                _phase("eyebrows", "Mengangkat alis", 15, "Angkat alis secara berkala.", "muscle_or_jaw"),
            ],
        ),
        _protocol(
            "settling-time-v1", "Settling-time test", "Contact stability after fitting the headset.",
            "contact_quality",
            [_phase("immediate", "Segera setelah dipasang", 60, "Diam setelah headset dipasang."),
             _phase("minute_1", "Menit pertama", 60, "Tetap diam."),
             _phase("minute_3", "Menit ketiga", 120, "Tetap diam."),
             _phase("minute_5", "Menit kelima", 120, "Tetap diam.")],
        ),
        _protocol(
            "gel-comparison-v1", "Gel versus no-gel", "Contact-quality comparison only; use compatible gel.",
            "contact_quality",
            [_phase("prepare", "Persiapan", 10, "Catat kondisi gel dan posisi headset."), _phase("still", "Diam", 60, "Diam, mata terbuka, jangan berbicara.")],
        ),
        _protocol(
            "mental-arithmetic-graded-v1", "Mental arithmetic graded", "Experimental graded silent subtraction.",
            "cognitive_task",
            [_phase("rest", "Istirahat", 30, "Diam dan tatap titik netral."),
             _phase("subtract_1", "Kurangi 1", 30, "Hitung mundur dikurangi 1 dalam hati.", difficulty=1),
             _phase("subtract_3", "Kurangi 3", 30, "Hitung mundur dikurangi 3 dalam hati.", difficulty=3),
             _phase("subtract_7", "Kurangi 7", 30, "Hitung mundur dikurangi 7 dalam hati.", difficulty=7),
             _phase("recovery", "Pemulihan", 30, "Berhenti menghitung dan kembali diam.")],
        ),
        _protocol(
            "reading-v1", "Reading experiment", "Light and complex reading comparison.",
            "reading",
            [_phase("rest", "Istirahat", 30, "Tatap titik netral."), _phase("light", "Teks ringan", 45, "Baca teks ringan dalam hati.", stimulus_id="light-001"), _phase("complex", "Teks kompleks", 45, "Baca teks kompleks dalam hati.", stimulus_id="complex-001"), _phase("question", "Pertanyaan", 20, "Jawab pertanyaan sederhana dalam hati."), _phase("recovery", "Pemulihan", 30, "Kembali diam.")],
        ),
        _protocol(
            "drowsiness-exploratory-v1", "Drowsiness exploratory", "Exploratory time-on-task protocol; not a clinical drowsiness detector.",
            "drowsiness_exploratory",
            [_phase("alert_rest", "Istirahat waspada", 60, "Duduk tenang dengan mata terbuka."), _phase("monotonous", "Tugas monoton", 180, "Ikuti tugas monoton dan tetap terjaga."), _phase("sleepiness_rating", "Rating kantuk", 30, "Masukkan self-reported sleepiness."), _phase("recovery", "Pemulihan", 60, "Kembali beristirahat.")],
        ),
        _protocol(
            "listening-speaking-v1", "Listening versus speaking", "Speech-contamination characterization.",
            "speech_artifact",
            [_phase("still", "Diam", 30, "Diam dan jangan berbicara."), _phase("listening", "Mendengarkan", 30, "Dengarkan audio tanpa berbicara."), _phase("silent_reading", "Membaca dalam hati", 30, "Baca teks tanpa bersuara."), _phase("speaking", "Berbicara", 30, "Baca teks dengan suara normal.", "muscle_or_jaw"), _phase("recovery", "Pemulihan", 30, "Kembali diam.")],
        ),
    ]
}


def list_protocols() -> list[ExperimentProtocol]:
    return list(BUILTIN_PROTOCOLS.values())


def get_protocol(protocol_id: str) -> ExperimentProtocol | None:
    return BUILTIN_PROTOCOLS.get(protocol_id)
