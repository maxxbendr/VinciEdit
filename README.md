# VinciEdit

AI editing for **DaVinci Resolve** on Windows. VinciEdit is a desktop app that works on the timeline you have open in
Resolve (the free version works):

- **Cut a video**: finds the pauses in your speech and builds a tight new timeline without them (the original stays untouched).
- **Captions**: transcribes your voice and places one editable Text+ caption per phrase, in a caption style you design.
- **Color grading**: build looks in the app or in Resolve, preview them on your own video, apply them to chosen clips.
- **B-roll**: suggests pictures from Wikimedia Commons (with credit lines) for the moments you talk about.
- **Music**: suggests songs from your own music folder, current charts, or free-to-use music for the mood of your video.
- **Chat**: ask questions or describe an edit in plain words.

Everything runs on your PC. The AI parts use **your own OpenAI, Anthropic or Google Gemini API key**; your footage is never uploaded.

## Download and install

**[⬇ Download the latest version (VinciEdit-win64.zip)](https://github.com/maxxbendr/VinciEdit/releases/latest/download/VinciEdit-win64.zip)**
— this link always gets the newest release. What changed in each version: [Releases](https://github.com/maxxbendr/VinciEdit/releases).

1. Unzip it somewhere permanent with a **short path** (for example `C:\VinciEdit`) and double-click **Setup.cmd**.
   A deep folder makes Windows stop unzipping with "Path too long" (0x80010135).
2. Open VinciEdit from the Start menu and paste your API key.
3. In Resolve, start **Workspace > Scripts > Utility > VinciEdit_Connections**.

### Updating from an older version

1. Download the latest zip (link above) and unzip it **over** your existing VinciEdit folder (replace the files).
   Your settings, styles and API key are kept.
2. Close VinciEdit and DaVinci Resolve, then double-click **Setup.cmd** again (it installs the new bridge).
3. Open Resolve and start **VinciEdit_Connections** again. If the app still behaves like the old version, end every
   `fuscript.exe` in Task Manager (or restart Windows) and start it once more: Resolve can keep an old copy running.

The full guide (requirements, troubleshooting, uninstall) is in [release/README.md](release/README.md), which also ships
inside the zip.

## How it works

DaVinci Resolve (free) doesn't allow outside programs to control it, so VinciEdit has two parts:

- `bridge/VinciEdit_Connections.py` runs **inside** Resolve (Scripts menu) and serves a small API on 127.0.0.1:8765.
  Every request needs a secret token that Setup creates per PC; browser requests are refused.
- `vinciedit/` is the app (Electron + React + TypeScript). Its window never talks to the bridge directly; the Electron main
  process does, through an allowlist. `tools/` holds the Python tools the app runs (speech with faster-whisper, OpenCV,
  ffmpeg, AI calls).

Every change to a timeline starts with a checkpoint (a copy of the timeline), and Undo goes back to it.

## Build from source

Needs Windows, Node.js 22+ and Python 3.12.

```powershell
cd vinciedit
npm install
node node_modules/electron/install.js
npm run start
```

```powershell
pip install -r release/requirements.txt
python tools/install_bridge.py
```

`python release/make_zip.py` builds the downloadable zip (`release/VinciEdit-win64.zip`).

## Your API key

The key is stored encrypted for your Windows user (Windows DPAPI) in `%USERPROFILE%\.editai\ai.json` and is only sent
to the provider you chose. Use a key made just for VinciEdit and set a spending limit at your provider: any program
running as your Windows user could decrypt it.

## License

[MIT](LICENSE)
