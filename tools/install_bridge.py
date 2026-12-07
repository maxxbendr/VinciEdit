"""Install the bridge into Resolve's Scripts menu with this machine's secret token.

  python tools/install_bridge.py

The token is created once in data/bridge_token.txt (read by the CLI and overlay) and written ONLY into the
installed copy of the bridge, never into bridge/VinciEdit_Connections.py. Always install with this script; a plain
file copy produces a bridge that refuses to start. Delete the token file and reinstall to rotate it.
"""
import json, os, re, secrets, time, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN_FILE = os.path.join(ROOT, "data", "bridge_token.txt")
SRC = os.path.join(ROOT, "bridge", "VinciEdit_Connections.py")
DEST_DIR = os.path.join(os.environ["APPDATA"], "Blackmagic Design", "DaVinci Resolve", "Support", "Fusion",
                        "Scripts", "Utility")


def token():
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    if not os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(secrets.token_urlsafe(32))
    return open(TOKEN_FILE, encoding="utf-8").read().strip()


def stop_running():
    """A bridge that is still running keeps serving its OLD code and OLD token (Resolve doesn't reload it), so an
    updated app couldn't connect. Stop it with the token of the copy installed now, before replacing that copy.
    Returns False if something still answers on the port afterwards."""
    url = "http://127.0.0.1:8765"
    for name in ("VinciEdit_Connections.py", "VinciEdit_Bridge.py", "EditAI_Bridge.py"):
        try:
            old = open(os.path.join(DEST_DIR, name), encoding="utf-8").read()
        except OSError:
            continue
        m = re.search(r'TOKEN = "([^"]+)"', old)
        if not m or m.group(1) == "__EDITAI_TOKEN__":
            continue
        try:
            urllib.request.urlopen(urllib.request.Request(url + "/stop", b"{}", {"Content-Type": "application/json",
                                                                                 "X-EditAI-Token": m.group(1)}), timeout=5)
            print("stopped the running bridge (start the new one from Resolve's menu)")
        except Exception:
            pass
    time.sleep(1)
    try:
        urllib.request.urlopen(url + "/status", timeout=3)
    except urllib.error.HTTPError:
        return False                                          # something answers (a bridge we have no token for)
    except Exception:
        return True
    return False


def main():
    free = stop_running()
    src = open(SRC, encoding="utf-8").read()
    placeholder = 'TOKEN = "__EDITAI_TOKEN__"'
    assert src.count(placeholder) == 1, "token placeholder missing from bridge source"
    os.makedirs(DEST_DIR, exist_ok=True)
    with open(os.path.join(DEST_DIR, "VinciEdit_Connections.py"), "w", encoding="utf-8") as f:
        f.write(src.replace(placeholder, f'TOKEN = "{token()}"'))
    for name in ("VinciEdit_Bridge.py", "EditAI_Bridge.py"):  # its older names in Resolve's menu
        old = os.path.join(DEST_DIR, name)
        if os.path.exists(old):
            os.remove(old)
    print("bridge installed (start it from Workspace > Scripts > Utility > VinciEdit_Connections)")
    if not free:
        print("NOTE: an older bridge is still running in DaVinci Resolve. Close Resolve completely (if it keeps running, "
              "end every fuscript.exe in Task Manager or restart Windows), then start VinciEdit_Connections again.")


if __name__ == "__main__":
    main()
