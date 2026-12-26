# SoftCue

SoftCue is a private, locally run Windows study assistant. It watches for
clear, sustained distraction cues—visible phone use, leaving the desk, looking
outside two calibrated study positions, or unrelated laptop activity—and sends
a gentle Windows notification.

It is a productivity aid, not an ADHD diagnostic or treatment tool.

## Platforms & Downloads

- **Android (`android/`):** Build locally with `.\gradlew.bat assembleDebug` inside `android/`, or download `SoftCue-v1.0.0.apk` from the **Releases** tab (`applicationId`: `com.softcue.app`). Includes the Pomodoro donut timer, optional on-device CameraX posture check (`FaceDetector` in memory), gentle nudge notifications, and local SQLite session history.
- **Windows Desktop (`softcue/`):** Full local AI vision assistant using YOLO11n, MediaPipe, SmolVLM2-500M, foreground window rules, and Windows DPAPI-encrypted evidence.

## What stays private

- Camera and screen analysis runs on this computer.
- Only the foreground application window is sampled, never the entire desktop.
- Frames are kept in memory unless an alert is triggered.
- Alert evidence is encrypted with Windows DPAPI, so it is tied to your Windows
  account, and is deleted after seven days.
- No facial recognition, cloud API, or training on your images is used.
- An internet connection is needed for initial setup and model downloads only.

## Install

Open PowerShell in this folder and run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\setup.ps1
```

The setup creates `.venv`, uses CUDA PyTorch if available (or installs CUDA
PyTorch), installs the app dependencies, and downloads YOLO11n plus
SmolVLM2-500M under:

```text
%LOCALAPPDATA%\SoftCue\models
```

Model downloads are sizeable and can take several minutes. To omit ambiguous
screen understanding and use app/title rules only, run this after dependency
installation:

```powershell
.\.venv\Scripts\python.exe -m softcue.model_setup --skip-vlm
```

## Run

```powershell
.\run.ps1
```

On first use:

1. Open **Settings** and choose Pomodoro defaults plus any optional
   allow/distraction keywords.
2. Select **Calibrate screen + notebook poses**.
3. Capture a normal screen-looking pose and a normal notebook-writing pose.
4. Enter a short study goal and start the session.

Pomodoro editing lives under **Settings** and includes Custom, Classic 25/5,
Deep work 50/10, and Quick start 15/3 presets. The Study session shows progress
as a circular donut around the remaining time. Distraction analysis pauses
during breaks, while the break timer, Pomodoro notifications, and Skip break
control remain available.

The live webcam preview and study-pose calibration are kept in the separate
**Camera** tab. Webcam frames are rendered only while that tab is open, although
local camera analysis can continue during an active focus phase.

Close the main window with its **X**, choose **Exit** from the tray menu, click
**Exit SoftCue** in Settings, or press **Ctrl+C** in the PowerShell window
to exit and turn the camera off completely. Pause suspends inference and screen
capture while leaving the camera preview available.

## Local data

Runtime data is stored under:

```text
%LOCALAPPDATA%\SoftCue
```

Session metadata is stored in SQLite (`softcue.sqlite3`). Images use `.dpapi`
files containing encrypted bytes, not viewable JPEG files. **Clear all local
history** removes sessions and event evidence while retaining model files.

## Troubleshooting

- **Camera does not open:** enable camera access for desktop apps in Windows
  Settings → Privacy & security → Camera, then restart SoftCue.
- **DroidCam:** connect the phone before starting a session, close OBS or other
  apps holding the feed, and select camera index `1`. SoftCue automatically
  falls back from DirectShow to Media Foundation for virtual cameras.
- **Screen model unavailable:** rerun `setup.ps1`. Camera monitoring and explicit
  app/title rules continue to work when the VLM is unavailable.
- **CUDA unavailable or out of memory:** close other GPU-heavy applications.
  YOLO falls back to CPU; ambiguous screen classification safely disables itself.
- **Too many head-direction alerts:** recalibrate in your actual chair, lighting,
  and notebook position, or choose Gentle sensitivity.

Ultralytics YOLO is AGPL-3.0 licensed. Reassess its licensing before
redistributing this project or incorporating it into a closed-source product.
