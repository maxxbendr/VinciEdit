"""Builds the public source folder for GitHub: publish/VinciEdit (app source only).

  python release/make_source.py

Included: editai (app source, no node_modules/dist), tools, bridge (token placeholder only), release scripts, README,
LICENSE (MIT), .gitignore. Left out: this PC's data/, tests (spike/), dev notes (CLAUDE.md), backups, designs, the
abandoned Tauri attempt. Refuses if the bridge token, the home folder path, an API-key-like text or a word from
VINCI_PRIVATE_WORDS (";"-separated) is in any file.
"""
import os, re, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "publish", "VinciEdit")

LICENSE = """MIT License

Copyright (c) 2026 VinciEdit contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

GITIGNORE = """node_modules/
dist/
data/
python-env/
__pycache__/
*.pyc
release/*.zip
publish/
"""


def copy(rel):
    src, dst = os.path.join(ROOT, rel), os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


def main():
    os.makedirs(OUT, exist_ok=True)
    for name in os.listdir(OUT):                                  # start clean, but keep the git link to GitHub (.git)
        if name != ".git":
            p = os.path.join(OUT, name)
            shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
    for rel in ("vinciedit/package.json", "vinciedit/package-lock.json", "vinciedit/index.html", "vinciedit/tsconfig.json",
                "vinciedit/tsconfig.node.json", "vinciedit/vite.config.ts"):
        copy(rel)
    for d in ("vinciedit/src", "vinciedit/electron"):
        for base, _, files in os.walk(os.path.join(ROOT, d)):
            for f in files:
                copy(os.path.relpath(os.path.join(base, f), ROOT))
    for f in sorted(os.listdir(os.path.join(ROOT, "tools"))):
        if f.endswith(".py"):
            copy("tools/" + f)
    copy("bridge/VinciEdit_Connections.py")
    for f in ("README.md", "Setup.cmd", "setup.ps1", "requirements.txt", "make_zip.py", "exe_icon.py", "make_source.py", "repo_README.md"):
        copy("release/" + f)
    shutil.copy2(os.path.join(HERE, "repo_README.md"), os.path.join(OUT, "README.md"))
    for name, text in (("LICENSE", LICENSE), (".gitignore", GITIGNORE)):
        open(os.path.join(OUT, name), "w", encoding="utf-8", newline="\n").write(text)
    check()
    n = sum(len(fs) for b, _, fs in os.walk(OUT) if ".git" not in b.split(os.sep))
    big = max(os.path.getsize(os.path.join(b, f)) for b, _, fs in os.walk(OUT) for f in fs)
    print(f"{OUT}: {n} files, largest {big / 1e6:.1f} MB")


def check():
    src = open(os.path.join(OUT, "bridge", "VinciEdit_Connections.py"), encoding="utf-8").read()
    assert src.count('TOKEN = "__EDITAI_TOKEN__"') == 1, "bridge must hold the token placeholder only"
    secrets = [os.path.expanduser("~"), os.path.expanduser("~").replace("\\", "/"), os.path.expanduser("~").replace("\\", "\\\\")]
    tok = os.path.join(ROOT, "data", "bridge_token.txt")
    if os.path.exists(tok):
        secrets.append(open(tok, encoding="utf-8").read().strip())
    secrets += [w for w in os.environ.get("VINCI_PRIVATE_WORDS", "").split(";") if w]
    key = re.compile(r"sk-(ant-)?[A-Za-z0-9_-]{20,}|AIza[A-Za-z0-9_-]{30,}")
    for base, _, files in os.walk(OUT):
        if ".git" in base.split(os.sep):
            continue
        for f in files:
            p = os.path.join(base, f)
            text = open(p, encoding="utf-8", errors="replace").read()
            for s in secrets:
                assert s.lower() not in text.lower(), f"private text in {os.path.relpath(p, OUT)}"
            assert not key.search(text), f"something like an API key in {os.path.relpath(p, OUT)}"
    print("checked: no token, key, home folder or private words")


if __name__ == "__main__":
    main()
