# TheraComAI EEG Android

Android 12+ realtime EEG acquisition prototype. It plots four channels at 256
Hz using either a deterministic development source or a Muse headset through
BrainFlow. Acquisition stays on Android; the existing FastAPI service remains
the preprocessing owner.

## Run synthetic mode

Open this directory in Android Studio, or run:

```powershell
gradle :app:assembleDebug
adb install -r app\build\outputs\apk\debug\app-debug.apk
```

Select **Synthetic** and tap **Mulai**.

## Enable Muse S

1. Download `brainflow-android.aar` from the official BrainFlow release page.
2. Copy it to `app/libs/brainflow-android.aar`.
3. Rebuild and install the app.
4. Turn the headset on, choose **Muse S** or **Muse S Athena**, grant Nearby
   Devices access, and tap **Mulai**.

The physical-device path requires a real Android device (API 31+) with BLE.
Raw EEG is held only in a 2-second in-memory display buffer and is not saved.

## Next integration boundary

The next production step is to add an authenticated main-backend upload client
that batches a completed baseline or turn into the existing `/baseline` and
`/turn/process` JSON contracts. Do not expose the preprocessing microservice
directly to an untrusted mobile client.
