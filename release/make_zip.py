"""Builds the downloadable app: release/VinciEdit-win64.zip (upload it as a GitHub Release asset; it's too big for a
normal repository file).

  python release/make_zip.py            (builds the page with `npm run build` first)
  python release/make_zip.py --no-build

Contents (one folder "VinciEdit"): Setup.cmd, README.md, app/ (Electron renamed to VinciEdit.exe, the app in
resources/app), tools/ (Python), bridge/ (source with the token PLACEHOLDER; Setup puts a new token in per PC),
setup/ (setup.ps1, requirements.txt), data/ (empty). Never included: this PC's data/ (token, styles, logs), the
API key (~/.editai), tests, backups, node_modules.
"""
import json, os, re, shutil, subprocess, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UI = os.path.join(ROOT, "vinciedit")
STAGE = os.path.join(tempfile.gettempdir(), "vinciedit-release", "VinciEdit")   # short path: Windows 260-char limit
ZIP = os.path.join(HERE, "VinciEdit-win64.zip")


def copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


def main():
    if "--no-build" not in sys.argv:
        subprocess.run("npm run build", cwd=UI, shell=True, check=True)
    if os.path.isdir(os.path.dirname(STAGE)):
        shutil.rmtree(os.path.dirname(STAGE))
    # Electron runtime -> app/, renamed
    shutil.copytree(os.path.join(UI, "node_modules", "electron", "dist"), os.path.join(STAGE, "app"))
    os.rename(os.path.join(STAGE, "app", "electron.exe"), os.path.join(STAGE, "app", "VinciEdit.exe"))
    sys.path.insert(0, HERE)
    import exe_icon                                              # the exe shows VinciEdit's icon, not Electron's
    exe_icon.set_icon(os.path.join(STAGE, "app", "VinciEdit.exe"), os.path.join(UI, "electron", "icon.ico"))
    default_app = os.path.join(STAGE, "app", "resources", "default_app.asar")
    if os.path.exists(default_app):
        os.remove(default_app)
    # the app itself -> app/resources/app
    res = os.path.join(STAGE, "app", "resources", "app")
    pkg = json.load(open(os.path.join(UI, "package.json"), encoding="utf-8"))
    os.makedirs(res)
    json.dump({"name": "vinciedit", "productName": "VinciEdit", "version": pkg["version"], "main": "electron/main.cjs"},
              open(os.path.join(res, "package.json"), "w", encoding="utf-8"), indent=2)
    for f in ("main.cjs", "preload.cjs", "ai.cjs", "colors.cjs", "icon.png", "icon.ico"):
        copy(os.path.join(UI, "electron", f), os.path.join(res, "electron", f))
    shutil.copytree(os.path.join(UI, "dist"), os.path.join(res, "dist"))
    # Python tools, bridge, setup
    for f in sorted(os.listdir(os.path.join(ROOT, "tools"))):
        if f.endswith(".py"):
            copy(os.path.join(ROOT, "tools", f), os.path.join(STAGE, "tools", f))
    bridge = open(os.path.join(ROOT, "bridge", "VinciEdit_Connections.py"), encoding="utf-8").read()
    assert bridge.count('TOKEN = "__EDITAI_TOKEN__"') == 1, "the bridge source must hold the token placeholder only"
    copy(os.path.join(ROOT, "bridge", "VinciEdit_Connections.py"), os.path.join(STAGE, "bridge", "VinciEdit_Connections.py"))
    for f in ("setup.ps1", "requirements.txt"):
        copy(os.path.join(HERE, f), os.path.join(STAGE, "setup", f))
    for f in ("Setup.cmd", "README.md"):
        copy(os.path.join(HERE, f), os.path.join(STAGE, f))
    os.makedirs(os.path.join(STAGE, "data"))
    check()
    if os.path.exists(ZIP):
        os.remove(ZIP)
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        base = os.path.dirname(STAGE)
        for d, dirs, files in os.walk(STAGE):
            rel = os.path.relpath(d, base)
            if not files and not dirs:
                z.writestr(rel.replace(os.sep, "/") + "/", "")
            for f in files:
                z.write(os.path.join(d, f), os.path.join(rel, f))
    print(f"{ZIP}  {os.path.getsize(ZIP) / 1e6:.0f} MB")


def check():
    """Nothing private from this PC goes into the zip."""
    secrets = []
    tok = os.path.join(ROOT, "data", "bridge_token.txt")
    if os.path.exists(tok):
        secrets.append(open(tok, encoding="utf-8").read().strip())
    home = os.path.expanduser("~")
    words = [w for w in (os.environ.get("VINCI_PRIVATE_WORDS", "") .split(";")) if w]
    pat = re.compile(r"sk-(ant-)?[A-Za-z0-9_-]{20,}|AIza[A-Za-z0-9_-]{30,}")
    for d, _, files in os.walk(STAGE):
        if os.path.join("app", "resources", "app") not in d and os.sep + "app" in d and "resources" not in d:
            continue                                            # Electron's own binaries
        for f in files:
            if not f.endswith((".py", ".cjs", ".js", ".html", ".css", ".json", ".md", ".ps1", ".cmd", ".txt")):
                continue
            text = open(os.path.join(d, f), encoding="utf-8", errors="replace").read()
            for s in secrets + words + [home]:
                assert s not in text, f"private text in {f}"
            assert not pat.search(text), f"something like an API key in {f}"
    print("checked: no token, key or home folder in the zip")


if __name__ == "__main__":
    main()
