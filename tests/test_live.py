from fastapi.testclient import TestClient

from app.live import _append_rolling, app
from app.trials import TrialRepository


def test_live_monitor_page_is_available() -> None:
    response = TestClient(app).get("/")

    assert response.status_code == 200
    assert "EEG Live Monitor" in response.text
    assert "/ws/eeg" in response.text
    assert "Uji EEG Terpandu" in response.text
    assert "/api/protocols" in response.text
    assert "Tambah marker" in response.text


def test_live_buffer_retains_only_recent_samples() -> None:
    rolling = {"TP9": [1.0, 2.0]}

    _append_rolling(rolling, {"TP9": [3.0, 4.0], "AF7": [5.0]}, limit=3)

    assert rolling == {"TP9": [2.0, 3.0, 4.0], "AF7": [5.0]}


def test_trial_can_be_saved_listed_and_downloaded(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("app.live.trial_repository", TrialRepository(tmp_path))
    payload = {
        "participant_id": "user-001",
        "notes": "quiet room",
        "electrode_condition": "gel",
        "device_model": "synthetic",
        "sample_rate_hz": 250,
        "channel_names": ["Fz", "Cz"],
        "raw_streams": {
            "default": {
                "sample_rate_hz": 250,
                "rows": {"eeg_Fz": [1.0, 2.0], "timestamp": [10.0, 10.004]},
            }
        },
        "stages": [
            {
                "name": "Diam",
                "sample_count": 20,
                "quality": 1,
                "artifact": 0,
                "delta": 0.2,
                "theta": 0.2,
                "alpha": 0.2,
                "beta": 0.2,
                "gamma": 0.2,
            }
        ],
    }
    client = TestClient(app)

    created = client.post("/api/trials", json=payload)
    listed = client.get("/api/trials")
    downloaded = client.get(
        f"/api/trials/{created.json()['trial_id']}/download"
    )
    raw = client.get(f"/api/trials/{created.json()['trial_id']}/raw")
    manifest = client.get(f"/api/trials/{created.json()['trial_id']}")
    ai_summary = client.get(f"/api/trials/{created.json()['trial_id']}/ai-summary")

    assert created.status_code == 201
    assert created.json()["session_id"].startswith("session-")
    assert created.json()["label"] == "Eyes open / eyes closed repeated"
    assert listed.json()[0]["participant_id"] == "user-001"
    assert listed.json()[0]["electrode_condition"] == "gel"
    assert downloaded.status_code == 200
    assert downloaded.json()["stages"][0]["alpha"] == 0.2
    assert downloaded.json()["raw_data_file"] == "raw.json.gz"
    assert raw.status_code == 200
    assert raw.headers["content-type"] == "application/gzip"
    assert manifest.json()["schema_version"] == "1.0.0"
    assert manifest.json()["privacy"]["raw_sensitive"] is True
    assert ai_summary.json()["raw_reference"]["included_in_ai_payload"] is False


def test_local_protocol_and_device_endpoints() -> None:
    client = TestClient(app)
    protocols = client.get("/api/protocols")
    models = client.get("/api/devices/models")

    assert protocols.status_code == 200
    assert len(protocols.json()) == 10
    assert client.get("/api/protocols/eyes-open-closed-v1").status_code == 200
    assert {item["model"] for item in models.json()} == {
        "muse-s", "muse-s-athena", "synthetic"
    }
