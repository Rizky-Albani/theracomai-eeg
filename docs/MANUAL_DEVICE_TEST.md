# Manual Muse S Device Test

This CLI verifies direct acquisition and the normalization pipeline before the
FastAPI integration is used. It is a local engineering tool, not a production
device-ingestion path.

BrainFlow's current supported-board documentation lists native BLE support for
standard Muse S and Muse S Athena on Windows 10 build 19041 or newer, macOS
10.15 or newer, and Linux with additional BLE build requirements:

- [BrainFlow supported boards](https://brainflow.readthedocs.io/en/stable/SupportedBoards.html)
- [BrainFlow data format](https://brainflow.readthedocs.io/en/stable/DataFormatDesc.html)

## 1. Install

Run on the host operating system, not inside the API Docker container:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[device,test]"
```

The `device` extra installs BrainFlow. The normal API installation does not.

## 2. Verify without hardware

```powershell
theracomai-muse --model synthetic --duration 2 --settle-seconds 0
```

Expected result:

- exit code `0`;
- JSON printed to standard output;
- `signal_quality`, normalized band power, ratios, and per-channel features;
- no raw sample arrays in the printed summary.

### Browser-based live monitor

Start the local-only monitor:

```powershell
theracomai-eeg-live
```

Open `http://127.0.0.1:8001`. Select `Synthetic` to validate the interface,
or select the appropriate Muse protocol and optionally enter its serial number
or BLE address. The WebSocket transports short raw chunks only to the local
browser for plotting. It does not persist them, expose them as a downstream
analysis result, or alter the production HTTP service.

After streaming is stable, **Uji EEG Terpandu** presents a 10-second setup and
four 30-second stages: eyes-open rest, eyes-closed rest, silent subtraction,
and eyes-open recovery. The browser averages the live normalized previews for
each stage and shows a comparison table. These results are technical,
non-clinical observations; the interface makes no mental-state diagnosis.
Every completed trial saves a derived JSON summary and a separate compressed
raw JSON file in the participant/session/trial hierarchy under `captures/`.
The raw file includes all rows from
each available BrainFlow preset: EEG, timestamps, IMU (accelerometer and
gyroscope), and PPG/optical/battery channels when supported. Both downloads
appear in the interface history. Participant ID and notes are optional.
The summary records per-preset start and end sample indices for every stage so
the corresponding raw intervals can be reconstructed later.
Select **Pakai gel** or **Tanpa gel** before each run when comparing electrode
contact conditions. Use gel only when it is compatible with the headset and
sensor materials, and keep every other test condition as similar as possible.

## 3. Prepare Muse S

1. Charge and turn on the headset.
2. Close the Muse mobile app and any other program connected to the headset.
3. Enable Bluetooth on the host.
4. Wear the device and establish sensor contact if signal quality is being
   evaluated. A powered device on a desk can test transport but not meaningful
   EEG quality.

Standard Muse S uses `--model muse-s`. A device using the newer Athena BLE
protocol uses `--model muse-s-athena`.

## 4. Capture and normalize

First run a short contact/transport preview.

Standard Muse S:

```powershell
.\.venv\Scripts\theracomai-muse.exe --mode preview --model muse-s `
  --duration 10 `
  --output captures\normalized.json
```

Muse S Athena:

```powershell
.\.venv\Scripts\theracomai-muse.exe --mode preview `
  --model muse-s-athena --duration 10 `
  --output captures\normalized.json
```

The CLI:

1. connects through native BLE;
2. discards two seconds of startup data;
3. collects the requested number of samples;
4. preserves BrainFlow electrode names;
5. runs the existing missing-value, filtering, artifact, window, and feature
   pipeline;
6. prints and optionally writes normalized JSON.

## 5. Create a guided baseline

For therapeutic communication training, use a calm eyes-open baseline so the
calibration condition is closer to an awake conversation than an eyes-closed
rest recording.

```powershell
.\.venv\Scripts\theracomai-muse.exe --mode baseline --model muse-s `
  --user-id user-001 `
  --output captures\baseline-user-001.json
```

Baseline duration defaults to 60 seconds and cannot be shorter than 30 seconds.
The CLI displays these instructions and waits for confirmation:

1. Sit comfortably in a quiet place.
2. Fit Muse so its sensors make stable contact.
3. Keep eyes open and look at one neutral point.
4. Breathe normally.
5. Do not speak, chew, or move the head or body.
6. Remain in that condition until capture ends.

Do not ask the participant to solve a task, intentionally control breathing,
or force a particular emotion. The baseline should represent their ordinary
calm, awake state.

The output is a versioned `EEGBaselineProfile` containing signal quality and
feature statistics. Repeat calibration if movement or artifact warnings are
substantial.

## 6. Compare a manual turn with the baseline

After creating a baseline, record a normal test turn:

```powershell
.\.venv\Scripts\theracomai-muse.exe --mode turn --model muse-s `
  --baseline-file captures\baseline-user-001.json `
  --session-id manual-session-001 `
  --turn-id turn-001 `
  --duration 10 `
  --output captures\turn-001.json
```

The command reads the `user_id` and baseline version from the file. Its output
matches `EEGProcessingResponse`: absolute features, deviations, z-scores,
signal quality, confidence, and explicitly non-clinical proxies.

## 7. Select a specific headset

Autodiscovery is the default. If multiple devices exist or discovery is
unreliable:

```powershell
.\.venv\Scripts\theracomai-muse.exe --model muse-s --duration 10 `
  --serial-number "Muse-XXXX" `
  --output captures\normalized.json
```

Or use a BLE address:

```powershell
.\.venv\Scripts\theracomai-muse.exe --model muse-s --duration 10 `
  --mac-address "00:11:22:33:44:55"
```

`--timeout` controls BrainFlow device discovery. Default: 10 seconds.

## 8. Optional raw capture

Raw values are never written by default. To save an API-ready EEG fragment:

```powershell
.\.venv\Scripts\theracomai-muse.exe --model muse-s --duration 10 `
  --output captures\normalized.json `
  --raw-output captures\raw.json
```

`captures/` is ignored by Git. Treat the raw file as sensitive. BrainFlow
reports EXG values in microvolts where supported.

The raw file contains:

```json
{
  "captured_at": "2026-07-26T05:00:00Z",
  "device_model": "muse-s",
  "sample_rate_hz": 256.0,
  "sample_unit": "microvolts",
  "eeg": {
    "channels": {
      "TP9": [],
      "AF7": [],
      "AF8": [],
      "TP10": []
    }
  }
}
```

Copy `sample_rate_hz` and `eeg` into a `/baseline` or `/turn/process` request
and add the required IDs and timestamp. The shortened arrays above illustrate
shape only.

## 9. Useful options

| Option | Default | Purpose |
|---|---:|---|
| `--mode` | `preview` | Preview, create baseline, or compare a turn |
| `--duration` | mode-specific | 10 seconds for preview/turn; 60 for baseline |
| `--settle-seconds` | `2` | Startup data discarded before capture |
| `--capture-grace-seconds` | `2` | Extra time allowed to reach target samples |
| `--timeout` | `10` | BLE discovery/connection timeout |
| `--other-info` | empty | BrainFlow Muse preset/startup options |
| `--debug` | off | Enable BrainFlow device logs |
| `--output` | none | Write normalized summary |
| `--raw-output` | none | Explicitly write raw EEG |
| `--user-id` | none | Required when creating a baseline |
| `--baseline-file` | none | Required for manual turn comparison |
| `--session-id` | none | Required in turn mode |
| `--turn-id` | none | Required in turn mode |
| `--countdown` | `5` | Guided baseline countdown |
| `--no-prompt` | off | Skip guidance wait for automation only |

Increase `--capture-grace-seconds` if the real device clock or BLE delivery is
slightly slower than the nominal rate.

## 10. Troubleshooting

### `BrainFlow device error`

- Confirm the selected model: standard Muse S and Athena use different board
  protocols.
- Close every app already connected to Muse.
- Turn Bluetooth off and on, then restart Muse.
- Try `--serial-number` or `--mac-address`.
- Add `--debug` and inspect BrainFlow's device log.

### Not enough EEG samples

- Increase `--duration` and `--capture-grace-seconds`.
- Move closer to the Bluetooth adapter.
- Ensure the headset remains powered and connected.

### All windows rejected

- Improve electrode contact.
- Check that the correct board model and EEG preset are selected.
- Inspect raw output only when necessary; do not weaken artifact thresholds
  solely to make one capture pass.

### Linux cannot discover Muse

BrainFlow documents additional `libdbus` packages and may require a
source build with BLE enabled. Follow the supported-board instructions linked
above.

## 11. Manual acceptance checklist

- Synthetic command exits successfully.
- Physical device connects without another Muse app running.
- Channel names are `TP9`, `AF7`, `AF8`, and `TP10` for the common
  four-channel preset.
- Sample rate is reported as 256 Hz for the common Muse EEG preset.
- Sample count is at least `duration * sample_rate`.
- Normalized band powers sum to approximately `1`.
- Raw arrays are absent from normalized output.
- Repeating the test while worn produces no transport or flatline errors.
- Guided baseline JSON is created and can be loaded by turn mode.
- Turn output contains `baseline_comparison` and the expected baseline version.

This checklist validates connectivity and software flow only. It does not
validate clinical meaning or measurement accuracy.
