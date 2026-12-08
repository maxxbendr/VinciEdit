# VinciEdit

AI editing for DaVinci Resolve on Windows: cut out pauses, make captions, color grading, b-roll pictures, music
suggestions, and a chat that edits the timeline that's open in Resolve. Everything runs on your PC. The AI uses
**your own** OpenAI, Anthropic or Google Gemini API key.

## What you need

- Windows 10 or 11 (64-bit)
- DaVinci Resolve 20 (the free version works)
- Python 3.12 (Setup can install it for you with winget; 3.11 and 3.13 also work)
- An API key from OpenAI (https://platform.openai.com/api-keys), Anthropic (https://console.anthropic.com/settings/keys)
  or Google Gemini (https://aistudio.google.com/apikey)
- About 1.5 GB of free space (the app, Python packages, and the speech model that is downloaded the first time you use it)

## Install

Newest version: https://github.com/maxxbendr/VinciEdit/releases/latest/download/VinciEdit-win64.zip

1. Unzip `VinciEdit-win64.zip` somewhere permanent, for example `C:\VinciEdit` or your Documents folder.
   (Don't run it from inside the zip. Keep the path short: a deep folder fails with "Path too long".)
2. Double-click **Setup.cmd**. It:
   - finds Python (or offers to install Python 3.12),
   - installs the Python packages into the `python-env` folder next to the app,
   - installs the **VinciEdit_Connections** bridge into DaVinci Resolve's Scripts menu,
   - adds VinciEdit to the Start menu and the Desktop.
   If Windows shows "Windows protected your PC", click *More info* > *Run anyway* (the app is not code-signed).
3. Open **VinciEdit** from the Start menu. The first start asks for your API key. It is stored encrypted for your
   Windows user (`%USERPROFILE%\.editai\ai.json`) and is only sent to the provider you chose.

## Update to a new version

1. Download the newest zip (link above) and unzip it **over** your existing VinciEdit folder (replace the files).
   Your settings, styles (the `data` folder) and API key are kept.
2. Close VinciEdit and DaVinci Resolve, then double-click **Setup.cmd** again. It installs the new bridge.
3. Open Resolve and start **VinciEdit_Connections** again. If VinciEdit still behaves like the old version, end every
   `fuscript.exe` in Task Manager (or restart Windows) and start it once more: Resolve can keep an old copy running.

## Every time you edit

1. Open DaVinci Resolve and your project.
2. In Resolve: **Workspace > Scripts > Utility > VinciEdit_Connections**. This starts the bridge (it only listens on
   this PC, 127.0.0.1:8765, and needs a secret token that only your VinciEdit has).
3. Open VinciEdit. The status at the top turns green when it sees Resolve.

Tip: right-click VinciEdit in the Start menu > *Pin to taskbar*.

## Good to know

- VinciEdit works on copies: edits start with a checkpoint (a copy of the timeline), and Undo goes back to it.
- The first time you cut a video or make captions, the speech model (~500 MB) is downloaded once.
- Costs: AI requests are billed by your provider. Set a spending limit there and use a key made just for VinciEdit.
- If you move the VinciEdit folder, run **Setup.cmd** again (it fixes the shortcuts and the bridge).
- Settings and styles are saved in the `data` folder next to the app.

## Optional extras (not set up by Setup.cmd)

- **Motion graphics b-roll** needs HyperFrames and Node.js. Without it, b-roll "Pictures from the internet" still works.
- **More precise caption timing** uses WhisperX in a separate Python environment at `%USERPROFILE%\.editai\whisperx`.
  Without it, captions use faster-whisper timings.

## Uninstall

Delete the VinciEdit folder, the two VinciEdit shortcuts, `%USERPROFILE%\.editai`, and
`%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Utility\VinciEdit_Connections.py`.

## Troubleshooting

- *"Path too long" (error 0x80010135) while unzipping*: the folder you unzip into is too deep (Windows allows 260
  characters in a path). Unzip to a short place such as `C:\VinciEdit` instead.

- *After an update VinciEdit won't connect*: Resolve is still running the old bridge. Close Resolve completely (if
  that's not enough, end every `fuscript.exe` in Task Manager or restart Windows), then start VinciEdit_Connections again.
- *VinciEdit_Connections is not in Resolve's menu*: restart Resolve after running Setup. Resolve's script menu needs
  Python installed for all of Resolve (the Python that Setup used).
- *"The bridge isn't running"*: start VinciEdit_Connections from Resolve's menu again (start it again after you restart Resolve).
- *Setup stops at the packages*: check the internet connection and run Setup.cmd again.
