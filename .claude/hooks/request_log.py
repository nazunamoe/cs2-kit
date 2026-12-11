"""Log user prompts and real turn ends so `agent.py resume` can tell an interrupted request.

UserPromptSubmit (this script) appends {"event": "prompt", ...}. The turn end is appended by
stop_gate.py, and only when it lets the turn end: a blocked Stop continues the turn, so it must
not count as an answer. A prompt with no stop after it (in its session) was never answered:
the computer turned off or the session died mid-turn. The log stays local (projects/ is
gitignored). A logging failure never blocks the prompt.
"""
import datetime
import json
import os
import sys

MAX_LINES = 400
KIT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOG = os.path.join(KIT, "projects", ".requests.jsonl")


def read_payload():
    try:
        return json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace") or "{}")
    except ValueError:
        return {}


def append(event, payload, text=None):
    """One appended line (safe with two sessions writing at once); trim the file only when it is long."""
    try:
        try:
            with open(os.path.join(KIT, "projects", ".current"), encoding="utf-8") as f:
                current = f.read().strip()
        except OSError:
            current = None
        record = {"ts": datetime.datetime.now().isoformat(timespec="seconds"),
                  "session": payload.get("session_id"), "project": current, "event": event}
        if text is not None:
            record["text"] = text[:2000]
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        if os.path.getsize(LOG) > 600 * MAX_LINES:
            with open(LOG, encoding="utf-8") as f:
                lines = f.read().splitlines()
            if len(lines) > MAX_LINES:
                tmp = LOG + ".%d.tmp" % os.getpid()
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines[-MAX_LINES:]) + "\n")
                os.replace(tmp, LOG)
    except Exception:  # noqa: BLE001 - logging must never block a prompt or a turn end
        pass


if __name__ == "__main__":
    payload = read_payload()
    if payload.get("hook_event_name") == "UserPromptSubmit":
        append("prompt", payload, str(payload.get("prompt") or ""))
