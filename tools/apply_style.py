"""Shared helpers for steps that change the timeline: pause-aware bridge steps (used by tools/color.py, find_pauses.py, brain.py).
The old one-click "Apply style" (pacing + color of editing styles) was removed with the pacing feature (2026-12-06).
"""
import os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vinciedit_cli as cli  # noqa: E402
import prog  # noqa: E402


def progress(msg):
    print("PROGRESS " + msg, file=sys.stderr, flush=True)


def safe_name(name):
    n = (name or "").lower()
    # checkpoints are the way back: never edit one, even though its label may contain "test"
    return not n.startswith(("vinciedit checkpoint", "editai checkpoint")) and any(w in n for w in ("test", "copy"))


POLL_SECONDS, MAX_PAUSE_SECONDS = 1.0, 30 * 60


def wait_while_paused(in_task):
    """Hold here while paused and carry on from the same spot afterwards.
    While applying (in_task), ending the task (the overlay's Cancel) abandons the rest."""
    waited, announced = 0.0, False
    while True:
        status = cli.get("/status")
        if in_task and not status.get("task"):
            raise SystemExit("cancelled")
        if not status.get("paused"):
            if announced:
                prog.hold(False)
            return
        if not in_task:
            raise SystemExit("VinciEdit is paused. Press ▶ first.")
        if not announced:
            prog.hold(True)
            announced = True
        time.sleep(POLL_SECONDS)
        waited += POLL_SECONDS
        if waited >= MAX_PAUSE_SECONDS:
            raise SystemExit("gave up after 30 minutes paused")


class Stop(Exception):
    pass


def step(op, args, done):
    while True:
        wait_while_paused(True)
        out = cli.post("/op", {"op": op, "args": args})
        if out.get("ok"):
            done.append(op)
            return out["result"]
        if not out.get("paused"):                       # a pause refusal is retried after resume
            raise Stop(out.get("error", "unknown error"))
