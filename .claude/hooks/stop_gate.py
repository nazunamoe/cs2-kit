import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from request_log import append, read_payload  # noqa: E402

payload = read_payload()


def allow():
    """Let the turn end, and record that it really ended (a blocked Stop continues the turn)."""
    append("stop", payload)
    print("{}")
    raise SystemExit(0)


if payload.get("stop_hook_active"):
    allow()

kit = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
current_path = os.path.join(kit, "projects", ".current")
try:
    with open(current_path, encoding="utf-8") as f:
        project = f.read().strip()
    with open(os.path.join(kit, "projects", project, "work", "agent_state.json"), encoding="utf-8") as f:
        state = json.load(f)
except (OSError, ValueError):
    allow()

stage = state.get("current_stage", "")
gate = state.get("last_gate") or {}
final_stage = stage.startswith(("final:", "fix:")) or (stage.startswith("review:") and gate.get("mode") == "final")


def human_review_recorded():
    """The agent already looked at the images and recorded NEEDS_HUMAN_REVIEW with a note and artifacts
    (e.g. no photo refs, so an eye-only comparison may not be PASS). Nothing else is failing or missing:
    repeating the block would only push toward a dishonest PASS/FAIL."""
    if state.get("visual_review") != "NEEDS_HUMAN_REVIEW":
        return False
    if not state.get("visual_review_note") or not state.get("visual_review_artifacts"):
        return False
    if any(v == "FAIL" for v in (gate.get("checks") or {}).values()):
        return False
    rest = [i for i in (gate.get("gate") or {}).get("incomplete", [])
            if not str(i).startswith(("visual_review=", "photo_attention="))]
    return not rest


def open_fix():
    """A fix begun in the last 24 h and not finished. Older or untimed ones (left from before quick runs kept
    fixes open) do not block; close them with `agent.py fix --cancel`."""
    import datetime
    started = (state.get("fix") or {}).get("started")
    try:
        return datetime.datetime.now() - datetime.datetime.fromisoformat(started) < datetime.timedelta(hours=24)
    except (TypeError, ValueError):
        return False


if open_fix():                           # a fix was begun but never finished (quick runs keep it open)
    next_action = state.get("next_action") or {}
    print(json.dumps({"decision": "block", "reason": "A fix is still open (%s). Finish it once: %s (or close it: agent.py fix --cancel)" % (
        state["fix"].get("request", "?"), next_action.get("command") or "agent.py fix --finish")}, ensure_ascii=False))
elif final_stage and gate.get("status") != "PASS" and not human_review_recorded():
    next_action = state.get("next_action") or {}
    reason = "Final gate is %s. Next action: %s (%s)" % (
        gate.get("status", "NOT_CHECKED"), next_action.get("command"), next_action.get("reason", "inspect state"))
    print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
else:
    allow()
