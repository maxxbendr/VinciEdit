"""Command-line tool for Claude Code ("the brain") to read and edit the live Resolve timeline via the bridge.

  python tools/vinciedit_cli.py status
  python tools/vinciedit_cli.py timeline            compact clip list with ids
  python tools/vinciedit_cli.py inbox               prompts typed in the overlay (pending only)
  python tools/vinciedit_cli.py done <inbox_id>     mark a prompt handled
  python tools/vinciedit_cli.py log                 recent operations
  python tools/vinciedit_cli.py op <name> k=v ...   e.g. op trim_clip id=<uid> head=4 tail=0
  python tools/vinciedit_cli.py edit "<label>" <op> k=v [--- <op> k=v ...]
        runs begin_task (checkpoint), the ops in order (stops on first failure), then end_task.

Ops: begin_task end_task restore disable_clip delete_clip add_marker add_track trim_clip
Values: true/false -> bool, digits -> int, otherwise string.
"""
import json, os, sys, urllib.request

TEST_PORT = os.environ.get("EDITAI_PORT")                # tests only: a stand-in bridge on this PC, never sent the real token
B = f"http://127.0.0.1:{int(TEST_PORT or 8765)}"


TOKEN_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "bridge_token.txt")


def auth():
    if TEST_PORT:
        return {"X-EditAI-Token": "test"}
    try:
        return {"X-EditAI-Token": open(TOKEN_FILE, encoding="utf-8").read().strip()}
    except FileNotFoundError:
        raise SystemExit("no bridge token yet: run  python tools/install_bridge.py")


def get(p):
    return json.load(urllib.request.urlopen(urllib.request.Request(B + p, headers=auth()), timeout=15))


def post(p, body, timeout=60):
    r = urllib.request.Request(B + p, json.dumps(body).encode(), {"Content-Type": "application/json", **auth()})
    try:
        return json.load(urllib.request.urlopen(r, timeout=timeout))
    except urllib.error.HTTPError as e:
        return json.load(e)


def val(v):
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    try:
        return int(v)
    except ValueError:
        return v


def parse_op(tokens):
    return tokens[0], {k: val(v) for k, v in (t.split("=", 1) for t in tokens[1:])}


def run(name, args):
    out = post("/op", {"op": name, "args": args})
    print(("OK   " if out.get("ok") else "FAIL ") + name, args, "->", out.get("result") or out.get("error"))
    return out.get("ok")


def main(a):
    cmd = a[0] if a else "status"
    if cmd == "status":
        print(json.dumps(get("/status")))
    elif cmd == "timeline":
        t = get("/timeline")
        print(f"{t['name']}  {t['fps']}fps  frames {t['start']}-{t['end']}")
        for tr in t["tracks"]:
            lock = " LOCKED" if tr["locked"] else ""
            print(f"{tr['type']}{tr['index']}{lock} ({len(tr['clips'])} clips)")
            for c in tr["clips"]:
                print(f"  {c['id']}  {c['name'][:28]:28} {c['start']}-{c['end']} dur {c['duration']}")
    elif cmd == "inbox":
        for m in get("/inbox"):
            if not m["done"]:
                print(f"#{m['id']} [{m['t']}] {m['text']}")
    elif cmd == "done":
        print(post("/inbox/done", {"id": int(a[1])}))
    elif cmd == "log":
        for e in get("/log")[-15:]:
            print(e["t"], "OK  " if e.get("ok") else "FAIL", e["op"], e.get("args"), e.get("error", ""))
    elif cmd == "op":
        name, args = parse_op(a[1:])
        sys.exit(0 if run(name, args) else 1)
    elif cmd == "edit":
        label, rest = a[1], a[2:]
        groups, cur = [], []
        for tok in rest:
            if tok == "---":
                groups.append(cur); cur = []
            else:
                cur.append(tok)
        groups.append(cur)
        if not run("begin_task", {"label": label}):
            sys.exit(1)
        ok = True
        try:
            for g in groups:
                if g and g[0] == "op":      # tolerate a leading "op" word
                    g = g[1:]
                name, args = parse_op(g)
                if not run(name, args):
                    ok = False
                    print("Stopped. Checkpoint available; use `op restore` to recover.")
                    break
        except Exception as e:
            ok = False
            print("CLI error:", e)
        finally:
            run("end_task", {})
        sys.exit(0 if ok else 1)
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
