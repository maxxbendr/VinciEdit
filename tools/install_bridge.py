"""Install the bridge into Resolve's Scripts menu with this machine's secret token.

  python tools/install_bridge.py

The token is created once in data/bridge_token.txt (read by the CLI and overlay) and written ONLY into the
installed copy of the bridge, never into bridge/VinciEdit_Connections.py. Always install with this script; a plain
file copy produces a bridge that refuses to start. Delete the token file and reinstall to rotate it.
"""
import os, secrets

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


def main():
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


if __name__ == "__main__":
    main()
