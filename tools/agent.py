# -*- coding: utf-8 -*-
"""Portable agent entry point. Run from the kit root with an explicit --project."""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

EXPLICIT_PROJECT = any(a == "--project" or a.startswith("--project=") for a in sys.argv[1:])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proj import ROOT, KIT, NAME  # noqa: E402
import state as project_state  # noqa: E402  (work/state.yaml projection)
from agent_actions import classify_gate  # noqa: E402

PY = sys.executable
STATE = os.path.join(ROOT, "work", "agent_state.json")
OBSERVATIONS = os.path.join(ROOT, "work", "observations.json")
ASSET_STATES = os.path.join(ROOT, "work", "assets")   # one mirror of agent_state.json per asset (the main file stays "last run")


def asset_mirror(asset):
    return os.path.join(ASSET_STATES, "".join(c if c.isalnum() or c in "-_." else "_" for c in asset) + ".json")


def find_mirror(query):
    """Exact asset name, else a unique case-insensitive substring of the mirrored assets."""
    names = sorted(f[:-5] for f in os.listdir(ASSET_STATES)) if os.path.isdir(ASSET_STATES) else []
    if query in names:
        return query
    hit = [n for n in names if query.lower() in n.lower()]
    if len(hit) == 1:
        return hit[0]
    raise SystemExit(f"--asset '{query}': " + ("ambiguous: " + ", ".join(hit) if hit else
                     "no saved state (run a cycle for that asset first; known: " + (", ".join(names) or "none") + ")"))


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {} if default is None else default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run(cmd, env=None):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


@contextlib.contextmanager
def refs_for_env(env_over):
    """When a run's env value names a per-asset refs file (refs/photo_refs_<value>.json, e.g. ASSET=D108 ->
    refs/photo_refs_D108.json), use it as photo_refs.json for that run only. The original file is restored byte for byte
    (or removed if there was none), also on errors."""
    dst = os.path.join(ROOT, "photo_refs.json")
    src = next((c for c in (os.path.join(ROOT, "refs", f"photo_refs_{v}.json") for v in (env_over or {}).values())
                if os.path.isfile(c)), None)
    original = None
    if src and os.path.isfile(dst):
        with open(dst, "rb") as f:
            original = f.read()
    wanted = None
    if src:
        with open(src, "rb") as f:
            wanted = f.read()
    if not src or original == wanted:
        yield None
        return
    sys.stderr.write("[refs] using %s for this run\n" % os.path.relpath(src, ROOT))
    shutil.copyfile(src, dst)
    try:
        yield src
    finally:
        if original is None:
            os.remove(dst)
        else:
            with open(dst, "wb") as f:
                f.write(original)


PITCH_INFO = re.compile(r"^INFO\s+(.+? pitch): .*?\(([+-]\d+)%\)")


def photo_attention(gate, limit=50):
    """INFO lines about floor/bay pitch that differ from the photo by >= limit %: the photo check never fails on them,
    but a facade that reads blank or wrongly spaced shows up here first."""
    out = []
    for line in (gate.get("photo") or {}).get("lines", []):
        m = PITCH_INFO.match(line)
        if m and abs(int(m.group(2))) >= limit:
            out.append("%s %s%%" % (m.group(1), m.group(2)))
    return out


def require_project():
    if not NAME or not EXPLICIT_PROJECT:
        raise SystemExit("agent.py requires --project <name>; ambient projects/.current is not accepted")


def command(mode, generator, extra=""):
    return f"python tools/agent.py cycle --project {NAME} --generator {generator} --mode {mode} --json{extra}"


EXIT_LOCKED = 3   # 0 PASS / 1 FAIL / 2 INCOMPLETE are gate results; a busy project is none of them


def _process_started(pid):
    """(alive, start_time_epoch or None). Windows: OpenProcess/GetExitCodeProcess (os.kill(pid, 0) would send Ctrl+C there)."""
    if pid <= 0:
        return False, None
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        handle = k32.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5, None           # 5 = access denied: it exists; 87 = no such process
        try:
            code = wintypes.DWORD()
            if k32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:   # 259 = STILL_ACTIVE
                return False, None
            created, ex1, ex2, ex3 = (wintypes.FILETIME() for _ in range(4))
            started = None
            if k32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(ex1), ctypes.byref(ex2), ctypes.byref(ex3)):
                ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
                started = ticks / 1e7 - 11644473600            # FILETIME (1601, 100 ns) -> unix epoch
            return True, started
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False, None
    except PermissionError:
        return True, None
    return True, None


def _lock_stale(path):
    """(stale, pid). A lock is stale when its process is gone, or the pid now belongs to a process that started after the lock was written."""
    try:
        with open(path, encoding="utf-8") as f:
            raw = f.read().strip()
        mtime = os.path.getmtime(path)
    except OSError:
        return True, None
    try:
        pid = int(json.loads(raw)["pid"]) if raw.startswith("{") else int(raw)
    except (ValueError, KeyError, TypeError):
        return True, None                                        # unreadable lock: nothing can be waiting on it
    alive, started = _process_started(pid)
    if not alive:
        return True, pid
    if started is not None and started > mtime + 2:              # pid was recycled by a newer process
        return True, pid
    return False, pid


@contextlib.contextmanager
def project_lock():
    path = os.path.join(ROOT, "work", "agent.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = None
    for attempt in (0, 1):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            stale, pid = _lock_stale(path)
            if stale and attempt == 0:
                sys.stderr.write(f"[lock] removed stale lock {path} (pid {pid} is not running)\n")
                try:
                    os.remove(path)
                except OSError:
                    pass
                continue
            msg = f"another agent run is active in {NAME}: {path} (pid {pid})"
            if "--json" in sys.argv[1:]:
                print(json.dumps({"status": "LOCKED", "project": NAME, "lock": path, "pid": pid, "message": msg}, ensure_ascii=False))
                sys.stderr.write(msg + "\n")
                raise SystemExit(EXIT_LOCKED)
            sys.stderr.write(msg + "\n")
            raise SystemExit(EXIT_LOCKED)
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "time": datetime.datetime.now().isoformat(timespec="seconds")}).encode("ascii"))
        os.close(fd)
        yield
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def review_command(gate, pin_asset=False):
    artifacts = []
    preview = (gate.get("artifacts") or {}).get("preview")
    if preview:
        artifacts.append(preview)
    if (gate.get("photo") or {}).get("checked"):
        folder = os.path.join(ROOT, "previews", "photo_check")
        if os.path.isdir(folder):
            artifacts += [os.path.join("previews", "photo_check", f) for f in sorted(os.listdir(folder)) if f.endswith(".png")]
    for line in (gate.get("tiles") or {}).get("detail", []):
        parts = line.split()
        if len(parts) > 1:
            artifacts.append(os.path.join("previews", "tiles", parts[1] + "_map.png"))
    artifacts = list(dict.fromkeys(path.replace(os.sep, "/") for path in artifacts))
    cmd = f"python tools/agent.py review --project {NAME} --status PASS --note \"reviewed current artifacts\""
    cmd += "".join(f" --artifact \"{path}\"" for path in artifacts)
    if pin_asset and gate.get("asset"):                    # several assets share the generator: review this one, not the last run
        cmd += f" --asset {gate['asset']}"
    return cmd


def builder_brief(gate, status):
    """Write a compact builder brief for a failing gate and return its summary."""
    if not gate or status == "PASS":
        return None
    info = classify_gate(gate)
    path = os.path.join(ROOT, "work", "logs", "builder_brief.md")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(info["brief"].rstrip() + "\n")
        info["path"] = os.path.relpath(path, ROOT).replace(os.sep, "/")
    except OSError as ex:  # noqa: BLE001 - a brief is advisory
        sys.stderr.write("[brief] write failed: %s\n" % ex)
    return info


def next_for(status, generator, mode="quick"):
    if status == "PASS":
        return {"command": None, "reason": "all requested checks passed"}
    if status == "INCOMPLETE":
        return {"command": command("final", generator), "reason": "run the missing final checks; FBX and LOD need Blender or the bpy module"}
    if status == "FAIL":
        return {"command": command(mode, generator), "reason": f"fix the reported errors, then rerun the {mode} check"}
    return {"command": f"python tools/agent.py doctor --project {NAME} --json", "reason": "inspect the project state"}


def update_status(state):
    gate = state.get("last_gate") or {}
    next_action = state.get("next_action") or {}
    lines = [
        "# STATUS.md - agent handoff",
        "",
        "## Current stage",
        state.get("current_stage", "not started"),
        "",
        "## Generator",
        state.get("generator", "not selected"),
        "",
        "## Last verification",
        gate.get("status", "NOT_CHECKED"),
        "",
        "## Next action",
        next_action.get("command") or next_action.get("reason", "inspect TASK.md"),
        "",
        "## Notes",
        "Machine state: work/agent_state.json. Photo observations: work/observations.json.",
        "Estimated values remain in building_spec_*.yaml with # estimated.",
        "",
    ]
    with open(os.path.join(ROOT, "STATUS.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def save_state(state):
    state["project"] = NAME
    state["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    write_json(STATE, state)
    asset = (state.get("last_gate") or {}).get("asset")
    if asset:
        write_json(asset_mirror(asset), state)
    update_status(state)


def emit(data, as_json, code=0):
    if as_json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        print(f"AGENT {data.get('status', 'OK')} project={NAME}")
        if data.get("next_action"):
            print("NEXT " + json.dumps(data["next_action"], ensure_ascii=False))
        for key in ("state", "gate", "contact_sheet", "observations", "log"):
            if data.get(key):
                print(f"{key.upper()} {data[key]}")
    raise SystemExit(code)


def parse_env(items):
    out = {}
    for item in items or []:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise SystemExit(f"--env expects KEY=VALUE (got '{item}')")
        out[key] = value
    return out


def parse_variants(spec):
    if not spec:
        return None, []
    key, sep, values = spec.partition("=")
    vals = [v for v in values.split(",") if v]
    if not sep or not key or not vals:
        raise SystemExit(f"--variants expects KEY=a,b,c (got '{spec}'), e.g. TOWER=L,I,M")
    return key, vals


STATUS_ORDER = ("FAIL", "NEEDS_HUMAN_REVIEW", "INCOMPLETE", "PASS")


def normalized_cycle(args):
    require_project()
    generator = os.path.abspath(args.generator)
    if not os.path.isfile(generator):
        raise SystemExit(f"generator not found: {args.generator}")
    base_env = parse_env(args.env)
    vkey, vvals = parse_variants(args.variants)
    with project_lock():
        if not vvals:
            result, code = cycle_once(args, generator, base_env, args.label)
            emit(result, args.json, code)
        runs, worst = [], 0
        for value in vvals:
            env = dict(base_env, **{vkey: value})
            label = f"{args.label or args.mode}_{value}"
            result, code = cycle_once(args, generator, env, label, pin_asset=True)
            result["variant"] = f"{vkey}={value}"
            runs.append(result)
            worst = max(worst, code)
        statuses = [r.get("status", "FAIL") for r in runs]
        status = next((s for s in STATUS_ORDER if s in statuses), "FAIL")
        summary = {"status": status, "project": NAME, "mode": args.mode, "variants": runs}
        failing = [r for r in runs if r.get("status") != "PASS"]
        if failing:
            summary["next_action"] = failing[0].get("next_action")
        emit(summary, args.json, worst)


def cycle_once(args, generator, env_over, label, pin_asset=False):
    """One gate run (with optional environment overrides for the generator). Returns (result dict, exit code); the caller holds the lock."""
    cmd = [PY, os.path.join(KIT, "tools", "cycle.py"), generator, "--mode", args.mode, "--json"]
    if label:
        cmd += ["--label", label]
    env = dict(os.environ, **env_over) if env_over else None
    with refs_for_env(env_over):
        code, log = run(cmd, env)
    os.makedirs(os.path.join(ROOT, "work", "logs"), exist_ok=True)
    log_path = os.path.join(ROOT, "work", "logs", "last_cycle.log")
    with open(log_path, "w", encoding="utf-8") as f:
        f.write(log)
    gate = None
    gate_path = None
    for line in log.splitlines():
        if line.startswith("[json] "):
            gate_path = line[7:].strip()
            gate = read_json(os.path.join(ROOT, gate_path), None)
    asset_name = (gate or {}).get("asset")
    mirror = asset_mirror(asset_name) if asset_name else None
    pending_fix = read_json(STATE).get("fix")                     # a fix in progress survives quick runs (of any asset)
    state = read_json(mirror) if mirror and os.path.isfile(mirror) else read_json(STATE)    # per-asset history when it exists
    if pending_fix:
        state["fix"] = pending_fix
    gen_hash = digest(generator)
    if state.get("generator_hash") != gen_hash:
        state["visual_review"] = "NOT_CHECKED"
    if gate is None:
        gate = {
            "status": "FAIL", "project": NAME, "generator": os.path.basename(generator), "mode": args.mode,
            "checks": {"build": "FAIL"}, "errors": [{"msg": "cycle failed before gate.json; see the raw log"}],
            "next_action": next_for("FAIL", os.path.basename(generator)),
        }
    preview_rel = (gate.get("artifacts") or {}).get("preview")
    preview_path = os.path.join(ROOT, preview_rel) if preview_rel else None
    preview_hash = digest(preview_path) if preview_path and os.path.isfile(preview_path) else None
    if args.mode != "quick" and state.get("reviewed_preview_hash") != preview_hash:
        state["visual_review"] = "NOT_CHECKED"
    status = gate.get("status", "FAIL")
    mismatch_keys = sorted(line.split(":", 1)[0] for line in (gate.get("photo") or {}).get("lines", [])
                           if line.startswith("PHOTO_MISMATCH"))
    signature = "\n".join(mismatch_keys)
    previous_signature = (state.get("mismatch_attempts") or {}).get("signature")
    attempts = state.get("mismatch_attempts") or {}
    if signature:
        attempts = {"signature": signature, "count": (attempts.get("count", 0) + 1) if signature == previous_signature else 1}
    else:
        attempts = {}
    human_pending = bool(signature and attempts.get("count", 0) >= 3 and status == "FAIL")
    visual_pending = status == "PASS" and args.mode != "quick" and state.get("visual_review") != "PASS"
    if human_pending:
        status = "NEEDS_HUMAN_REVIEW"
        gate["status"] = status
        gate.setdefault("checks", {})["photo_review"] = "NEEDS_HUMAN_REVIEW"
    elif visual_pending:
        attention = photo_attention(gate)
        status = "NEEDS_HUMAN_REVIEW" if attention else "INCOMPLETE"
        gate["status"] = status
        gate.setdefault("checks", {})["visual_review"] = "NOT_CHECKED"
        gate.setdefault("gate", {}).setdefault("incomplete", []).append("visual_review=NOT_CHECKED")
        if attention:
            gate["checks"]["photo_review"] = "NEEDS_HUMAN_REVIEW"
            gate["gate"]["incomplete"].append("photo_attention=" + "; ".join(attention))
    if (human_pending or visual_pending) and gate_path:
        write_json(os.path.join(ROOT, gate_path), gate)
    next_action = next_for(status, os.path.basename(generator), args.mode)
    if human_pending:
        next_action = {"command": None, "reason": "same photo mismatch reached 3 attempts; inspect the photo_refs and comparison sheets manually"}
    elif visual_pending:
        next_action = {"command": review_command(gate, pin_asset),
                       "reason": "inspect the listed current artifacts, then record the review"}
        if status == "NEEDS_HUMAN_REVIEW":
            next_action["reason"] = ("large photo pitch differences (%s); compare the same camera photo and model first, "
                                     "then record the review") % "; ".join(photo_attention(gate))
    if pending_fix and status == "PASS":
        env_flags = "".join(f" --env {k}={v}" for k, v in (pending_fix.get("env") or {}).items())
        next_action = {"command": f"python tools/agent.py fix --project {NAME} --generator {os.path.basename(generator)} --finish{env_flags} --json",
                       "reason": "a fix is open: keep iterating with quick + renders, then finish it once (final + outside-scope comparison)"}
    brief = builder_brief(gate, status)
    state.update({
        "current_stage": f"{args.mode}:{status}", "generator": os.path.relpath(generator, ROOT),
        "generator_hash": gen_hash, "current_preview_hash": preview_hash,
        "last_gate": gate, "mismatch_attempts": attempts, "next_action": next_action,
    })
    save_state(state)
    try:
        project_state.sync(state, gate, label or args.mode)
    except OSError as ex:  # noqa: BLE001 - the projection must not decide the gate
        sys.stderr.write("[state] write failed: %s\n" % ex)
    result = {
        "status": status, "project": NAME, "asset": gate.get("asset"), "checks": gate.get("checks", {}),
        "errors": gate.get("errors", []), "warnings": (gate.get("check") or {}).get("warnings", []),
        "photo_mismatch": (gate.get("photo") or {}).get("mismatch"),
        "action_tags": (gate.get("agent") or {}).get("action_tags", []), "next_action": state["next_action"],
        "builder_brief": brief,
        "gate": gate_path, "state": os.path.relpath(STATE, ROOT), "log": os.path.relpath(log_path, ROOT),
    }
    if args.jsonl:
        record = {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "mode": args.mode, "label": label or None, "status": status, "project": NAME,
            "generator": os.path.relpath(generator, ROOT), "generator_hash": gen_hash,
            "preview_hash": preview_hash, "checks": gate.get("checks", {}),
            "photo_mismatch": (gate.get("photo") or {}).get("mismatch"), "gate": gate_path,
            "next_action": state["next_action"].get("command") if state.get("next_action") else None,
        }
        jsonl_path = args.jsonl if os.path.isabs(args.jsonl) else os.path.join(ROOT, args.jsonl)
        try:
            os.makedirs(os.path.dirname(jsonl_path) or ".", exist_ok=True)
            with open(jsonl_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        except OSError as ex:  # noqa: BLE001 - logging must not decide the gate
            sys.stderr.write("[jsonl] write failed: %s\n" % ex)
    if args.brief:
        result = {"status": status, "project": NAME, "mode": args.mode, "next_action": state["next_action"]}
        if status != "PASS":
            result.update(checks=gate.get("checks", {}), gate=gate_path,
                          photo_mismatch=(gate.get("photo") or {}).get("mismatch"),
                          builder_brief=brief)
            errors = gate.get("errors", [])
            if errors:
                first = errors[0]
                result["error"] = {"key": first.get("key"), "message": first.get("msg"),
                                   "example": (first.get("examples") or [None])[0]}
    return result, 0 if status == "PASS" else 1 if status == "FAIL" else 2


def glb_mass(args):
    require_project()
    glb_args = args.glb_args[1:] if args.glb_args[:1] == ["--"] else args.glb_args
    if not any(value.lower().endswith((".glb", ".gltf")) for value in glb_args):
        photos_dir = os.path.join(ROOT, "photos")
        found = []
        for base, _, names in os.walk(photos_dir):
            found.extend(os.path.join(base, name) for name in sorted(names) if name.lower().endswith((".glb", ".gltf")))
        if len(found) != 1:
            raise SystemExit("pass one GLB path after --, or keep exactly one GLB/GLTF in photos/")
        glb_args = [found[0]] + glb_args
    code, log = run([PY, os.path.join(KIT, "tools", "glb_shape.py")] + glb_args)
    try:
        result = json.loads(log.strip().splitlines()[-1])
    except (ValueError, IndexError):
        result = {"status": "FAIL", "errors": [log.strip() or "GLB mass reconstruction failed"]}
    result.setdefault("next_action", {"command": None, "reason": "inspect the reconstructed mass before facade work"})
    emit(result, args.json, code)


def doctor(args):
    require_project()
    import importlib.util
    from run_blender import find_blender, find_bpy
    bpy = find_bpy(verbose=False)
    blender = None if bpy else find_blender(verbose=False)
    generators = sorted(f for f in os.listdir(ROOT) if f.endswith("_cs2.py"))
    scans = []
    for base, _, names in os.walk(os.path.join(ROOT, "photos")):
        scans.extend(os.path.relpath(os.path.join(base, f), ROOT).replace(os.sep, "/")
                     for f in sorted(names) if f.lower().endswith((".glb", ".gltf")))
    state = read_json(STATE)
    next_action = state.get("next_action") or {"command": None, "reason": "select a generator explicitly"}
    if scans and not state:
        next_action = {"command": f"python tools/agent.py glb-mass --project {NAME} --json -- {scans[0]} --list",
                       "reason": "GLB found: select building meshes and reconstruct simplified mass volumes before hand-drawing the mass"}
    result = {
        "status": "OK", "project": NAME, "project_root": ROOT,
        "generators": generators, "glb_files": scans,
        "dependencies": {n: importlib.util.find_spec(n) is not None for n in ("numpy", "PIL")},
        "blender": blender, "bpy": bpy, "fbx_engine": "bpy" if bpy else ("blender" if blender else None),
        "photo_refs": os.path.isfile(os.path.join(ROOT, "photo_refs.json")),
        "state": os.path.relpath(STATE, ROOT) if state else None,
        "current_stage": state.get("current_stage"), "visual_review": state.get("visual_review", "NOT_CHECKED"),
        "next_action": next_action,
    }
    emit(result, args.json)


REQUEST_LOG = os.path.join(KIT, "projects", ".requests.jsonl")   # written by .claude/hooks/request_log.py


def unanswered_requests(days=3.0, gap_min=10.0):
    """Prompts that never got a real turn end (power cut, crash, dead session), newest first.

    Per session: a prompt followed by another prompt with no turn end between them, more than gap_min
    minutes later, was cut off ("the computer died, carry on" typed into the same session); a quick
    follow-up is usually an Esc interrupt and is skipped. The last prompt of a session is cut off too,
    except in the newest session, whose last prompt is the turn running now. `resume --ack` hides them."""
    try:
        with open(REQUEST_LOG, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
    except (OSError, ValueError):
        return []
    acked = {(r.get("session"), r.get("of")) for r in rows if r.get("event") == "ack"}
    by_session, newest = {}, None
    for r in rows:
        if r.get("event") in ("prompt", "stop") and r.get("session"):
            by_session.setdefault(r["session"], []).append(r)
            newest = r["session"]

    def when(r):
        try:
            return datetime.datetime.fromisoformat(r.get("ts", ""))
        except ValueError:
            return None

    cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
    out = []
    for sid, seq in by_session.items():
        for i, r in enumerate(seq):
            if r["event"] != "prompt":
                continue
            nxt = seq[i + 1] if i + 1 < len(seq) else None
            if nxt is None:
                cut = sid != newest
            elif nxt["event"] == "prompt":
                t0, t1 = when(r), when(nxt)
                cut = bool(t0 and t1 and (t1 - t0).total_seconds() > gap_min * 60)
            else:
                cut = False
            t = when(r)
            if cut and t and t >= cutoff and (sid, r.get("ts")) not in acked:
                out.append({"session": sid, "ts": r.get("ts"), "project": r.get("project"),
                            "text": (r.get("text") or "")[:300]})
    return sorted(out, key=lambda r: r["ts"], reverse=True)


def ack_requests(pending):
    if not pending:
        return
    now = datetime.datetime.now().isoformat(timespec="seconds")
    with open(REQUEST_LOG, "a", encoding="utf-8") as f:
        for r in pending:
            f.write(json.dumps({"ts": now, "session": r["session"], "of": r["ts"], "event": "ack"}, ensure_ascii=False) + "\n")


def resume(args):
    require_project()
    pending = unanswered_requests()
    if getattr(args, "ack", False):
        ack_requests(pending)
        emit({"status": "OK", "acknowledged": len(pending), "next_action": None}, args.json)
    state = read_json(STATE, None)
    if not state:
        emit({"status": "NOT_CHECKED", "unanswered_requests": pending,
              "next_action": {"command": f"python tools/agent.py doctor --project {NAME} --json", "reason": "no saved state"}},
             args.json)
    next_action = dict(state.get("next_action") or {})
    if pending:
        next_action["reason"] = ("UNANSWERED REQUEST: a session ended mid-turn after the prompt in unanswered_requests; "
                                 "finish that request first (the gate status below predates it), then run "
                                 f"`python tools/agent.py resume --project {NAME} --ack`. " + str(next_action.get("reason") or ""))
    emit({"status": (state.get("last_gate") or {}).get("status", "NOT_CHECKED"),
          "unanswered_requests": pending,
          "current_stage": state.get("current_stage"), "generator": state.get("generator"),
          "visual_review": state.get("visual_review", "NOT_CHECKED"),
          "mismatch_attempts": state.get("mismatch_attempts", {}), "next_action": next_action,
          "state": os.path.relpath(STATE, ROOT),
          "state_yaml": project_state.STATE_NAME,
          "stages": project_state.summary().get("stages", {})}, args.json)


def photos(args):
    require_project()
    if args.page < 0 or not 1 <= args.page_size <= 100:
        raise SystemExit("photos requires --page >= 0 and 1 <= --page-size <= 100")
    from PIL import Image, ImageDraw
    source = os.path.join(ROOT, "photos")
    files = []
    for base, _, names in os.walk(source):
        for name in sorted(names):
            if os.path.splitext(name)[1].lower() in (".jpg", ".jpeg", ".png", ".webp"):
                files.append(os.path.join(base, name))
    manifest = os.path.join(ROOT, "work", "photo_manifest.json")
    previous = {r["file"]: r for r in read_json(manifest).get("photos", [])}
    records = []
    seen = {}
    for path in files:
        rel = os.path.relpath(path, ROOT)
        stat = os.stat(path)
        old = previous.get(rel, {})
        unchanged = old.get("mtime_ns") == stat.st_mtime_ns and old.get("bytes") == stat.st_size
        if unchanged:
            h = old["sha256"]
            size = old.get("size")
        else:
            h = digest(path)
        if not unchanged or not size:
            with Image.open(path) as im:
                size = im.size
        records.append({"file": rel, "sha256": h, "size": size, "mtime_ns": stat.st_mtime_ns,
                        "bytes": stat.st_size, "duplicate_of": seen.get(h)})
        seen.setdefault(h, rel)
    observations = read_json(OBSERVATIONS)
    for rec in records:
        rec["observed"] = rec["sha256"] in observations
    write_json(manifest, {"photos": records})
    start = args.page * args.page_size
    selected = records[start:start + args.page_size]
    thumbs = []
    for rec in selected:
        with Image.open(os.path.join(ROOT, rec["file"])) as im:
            im = im.convert("RGB")
            im.thumbnail((320, 220))
            tile = Image.new("RGB", (340, 260), "white")
            tile.paste(im, ((340 - im.width) // 2, 22))
            ImageDraw.Draw(tile).text((5, 5), rec["file"][:48], fill="black")
            thumbs.append(tile)
    if thumbs:
        cols = min(3, len(thumbs))
        sheet = Image.new("RGB", (cols * 340, ((len(thumbs) + cols - 1) // cols) * 260), "white")
        for i, tile in enumerate(thumbs):
            sheet.paste(tile, ((i % cols) * 340, (i // cols) * 260))
        out = os.path.join(ROOT, "previews", "agent_photos")
        os.makedirs(out, exist_ok=True)
        sheet_path = os.path.join(out, f"contact_sheet_{args.page:03d}.jpg")
        sheet.save(sheet_path, quality=88)
    else:
        sheet_path = None
    unobserved = [r["file"] for r in records if not r["observed"] and not r["duplicate_of"]]
    unobserved_page = [r["file"] for r in selected if not r["observed"] and not r["duplicate_of"]]
    emit({"status": "OK", "contact_sheet": os.path.relpath(sheet_path, ROOT) if sheet_path else None,
          "page": args.page, "pages": (len(records) + args.page_size - 1) // args.page_size,
          "unobserved_count": len(unobserved), "unobserved": unobserved_page, "manifest": os.path.relpath(manifest, ROOT),
          "next_action": {"command": None, "reason": "inspect one contact-sheet page, then crop only ambiguous regions"}}, args.json)


def evidence(args):
    require_project()
    evidence_args = args.evidence_args[1:] if args.evidence_args[:1] == ["--"] else args.evidence_args
    if not evidence_args:
        raise SystemExit("use agent.py evidence --project P -- <photo|feature|validate options>")
    code, log = run([PY, os.path.join(KIT, "tools", "evidence.py")] + evidence_args)
    try:
        result = json.loads(log.strip().splitlines()[-1])
    except (ValueError, IndexError):
        result = {"status": "FAIL", "errors": [log.strip() or "evidence tool failed"]}
    result.setdefault("next_action", {"command": None, "reason": "record observations by wall and confidence"})
    emit(result, args.json, code)


def probe(args):
    """Photo pixel -> model face/material/coordinate (tools/qa/probe.py). Read-only: needs the asset .blend from a final build."""
    require_project()
    probe_args = ["--shot", args.shot, "--frame", args.frame]
    for flag, values in (("--px", args.px), ("--frac", args.frac)):
        for v in values:
            probe_args += [flag, v]
    for flag, value in (("--asset", args.asset), ("--meta", args.meta)):
        if value:
            probe_args += [flag, value]
    if args.json:
        probe_args.append("--json")
    code, log = run([PY, os.path.join(KIT, "tools", "qa", "probe.py"), "--project", NAME] + probe_args)
    sys.stdout.write(log if log.endswith("\n") else log + "\n")
    raise SystemExit(0 if code == 0 else 1)


def colordiff(args):
    """Photo colour vs model material mismatches (tools/qa/color_diff.py). Read-only: needs the asset .blend from a final build."""
    require_project()
    cmd = [PY, os.path.join(KIT, "tools", "qa", "color_diff.py"), "--project", NAME, "--shot", args.shot, "--frame", args.frame,
           "--color", args.color, "--rows", str(args.rows), "--min-run", str(args.min_run), "--min-hits", str(args.min_hits)]
    for flag, value in (("--asset", args.asset), ("--meta", args.meta)):
        if value:
            cmd += [flag, value]
    if args.json:
        cmd.append("--json")
    code, log = run(cmd)
    sys.stdout.write(log if log.endswith("\n") else log + "\n")
    raise SystemExit(0 if code == 0 else 1)


def observe(args):
    require_project()
    path = os.path.abspath(args.photo)
    if not os.path.isfile(path):
        raise SystemExit(f"photo not found: {args.photo}")
    records = read_json(OBSERVATIONS)
    records[digest(path)] = {"file": os.path.relpath(path, ROOT), "side": args.side, "note": args.note,
                             "observed_at": datetime.datetime.now().isoformat(timespec="seconds")}
    write_json(OBSERVATIONS, records)
    emit({"status": "OK", "observations": os.path.relpath(OBSERVATIONS, ROOT),
          "next_action": {"command": None, "reason": "unchanged observed photos do not need to be read again"}}, args.json)


def assets(args):
    """Per-asset status from work/assets/*.json (one mirror per asset; agent_state.json is only the last run)."""
    require_project()
    rows = []
    for f in sorted(os.listdir(ASSET_STATES)) if os.path.isdir(ASSET_STATES) else []:
        s = read_json(os.path.join(ASSET_STATES, f))
        g = s.get("last_gate") or {}
        rows.append({"asset": f[:-5], "stage": s.get("current_stage"), "status": g.get("status"),
                     "visual_review": s.get("visual_review"), "generator": s.get("generator"), "updated_at": s.get("updated_at")})
    if not args.json:
        for r in rows:
            print(f"{r['asset']:46} {str(r['status']):10} review={r['visual_review']}  {r['stage']}  {r['updated_at']}")
    emit({"status": "OK", "assets": rows}, args.json)


def review(args):
    require_project()
    state = read_json(asset_mirror(find_mirror(args.asset))) if args.asset else read_json(STATE)
    gate = state.get("last_gate")
    if not gate:
        raise SystemExit("run a visual or final cycle before review")
    artifacts = []
    for path in args.artifact:
        absolute = os.path.abspath(path)
        if not os.path.isfile(absolute):
            raise SystemExit(f"review artifact not found: {path}")
        artifacts.append(os.path.relpath(absolute, ROOT).replace(os.sep, "/"))
    review_status = args.status
    if args.status == "PASS":
        expected_preview = ((gate.get("artifacts") or {}).get("preview") or "").replace(os.sep, "/")
        missing = []
        if not expected_preview or expected_preview not in artifacts:
            missing.append("current preview")
        if (gate.get("photo") or {}).get("checked") and not any(p.startswith("previews/photo_check/") for p in artifacts):
            missing.append("photo sheet")
        if (gate.get("tiles") or {}).get("checked") and not any(p.startswith("previews/tiles/") for p in artifacts):
            missing.append("tile map")
        if missing:
            review_status = "PARTIAL"
    state["visual_review"] = review_status
    state["visual_review_note"] = args.note
    state["visual_review_artifacts"] = [{"file": p, "sha256": digest(os.path.join(ROOT, p))} for p in artifacts]
    if review_status == "PASS":
        state["reviewed_preview_hash"] = state.get("current_preview_hash")
    gate.setdefault("checks", {})["visual_review"] = review_status
    if review_status == "PASS":
        gate["checks"].pop("photo_review", None)
    other_failure = any(value == "FAIL" for key, value in gate.get("checks", {}).items() if key != "visual_review")
    other_missing = gate.get("mode") == "final" and any(value in ("NOT_CHECKED", "NOT_CREATED")
                        for key, value in gate.get("checks", {}).items() if key != "visual_review")
    gate["status"] = ("FAIL" if args.status == "FAIL" or other_failure else "INCOMPLETE"
                      if other_missing or review_status != "PASS" else "PASS")
    incomplete = gate.setdefault("gate", {}).setdefault("incomplete", [])
    incomplete = [item for item in incomplete if not item.startswith(("visual_review=", "photo_attention="))]
    if review_status != "PASS":
        incomplete.append(f"visual_review={review_status}")
    gate["gate"]["incomplete"] = incomplete
    state["last_gate"] = gate
    state["current_stage"] = f"review:{gate['status']}"
    if review_status == "PARTIAL":
        state["next_action"] = {"command": review_command(gate, bool(args.asset)), "reason": "review all required current artifacts"}
    elif review_status == "NEEDS_HUMAN_REVIEW" and args.note and artifacts:
        state["next_action"] = {"command": None, "reason": "recorded as NEEDS_HUMAN_REVIEW with a note and the reviewed images: put it first in the report. "
                                "A same-camera photo comparison or the user's confirmation can later turn it into PASS"}
    elif review_status == "NEEDS_HUMAN_REVIEW":
        state["next_action"] = {"command": None, "reason": "recorded as NEEDS_HUMAN_REVIEW without a note or images: open the current artifacts and record the review again with --note and --artifact"}
    else:
        state["next_action"] = next_for(gate["status"], gate.get("generator", ""), gate.get("mode", "quick"))
    save_state(state)
    gate_path = os.path.join(ROOT, "output", gate.get("asset", ""), "_check", "gate.json")
    if gate.get("asset") and os.path.isfile(gate_path):
        write_json(gate_path, gate)
    emit({"status": gate["status"], "visual_review": review_status, "checks": gate.get("checks", {}),
          "next_action": state["next_action"]}, args.json,
         0 if gate["status"] == "PASS" else 1 if gate["status"] == "FAIL" else 2)


def fix(args):
    require_project()
    generator = os.path.abspath(args.generator)
    if not os.path.isfile(generator):
        raise SystemExit(f"generator not found: {args.generator}")
    with project_lock():
        state = read_json(STATE)
        if args.cancel:
            dropped = state.pop("fix", None)
            if dropped:
                state["current_stage"] = "fix:cancelled"
                state["next_action"] = {"command": None, "reason": "fix cancelled; the snapshot stays in " + str(dropped.get("snapshot"))}
                save_state(state)
            emit({"status": "OK", "cancelled": bool(dropped), "next_action": state.get("next_action")}, args.json)
        if not args.finish:
            asset = args.asset or (state.get("last_gate") or {}).get("asset")
            if not asset:
                raise SystemExit("fix begin needs --asset when no previous gate exists")
            code, log = run([PY, os.path.join(KIT, "tools", "compare.py"), "snap", os.path.join(ROOT, "output", asset)])
            if code != 0:
                raise SystemExit(log.strip())
            snap_line = next((l for l in log.splitlines() if l.startswith("[snap] ")), "")
            snapshot = snap_line[7:].strip()
            if not snapshot:
                raise SystemExit("compare.py did not return a snapshot")
            fix_env = parse_env(args.env)
            state["fix"] = {"request": args.request, "snapshot": snapshot, "asset": asset, "box": args.box, "env": fix_env,
                            "generator": os.path.relpath(generator, ROOT), "before_hash": digest(generator),
                            "started": datetime.datetime.now().isoformat(timespec="seconds")}
            state["current_stage"] = "fix:edit_pending"
            env_flags = "".join(f" --env {k}={v}" for k, v in fix_env.items())
            finish_cmd = f"python tools/agent.py fix --project {NAME} --generator {os.path.basename(generator)} --finish{env_flags} --json"
            state["next_action"] = {"command": finish_cmd, "reason": "edit only the requested scope, then run the command"}
            save_state(state)
            emit({"status": "EDIT_PENDING", "snapshot": snapshot, "next_action": state["next_action"]}, args.json)
        fix_state = state.get("fix")
        if not fix_state:
            raise SystemExit("no pending fix; run fix without --finish first")
        fix_env = dict(fix_state.get("env") or {}, **parse_env(args.env))
        fix_label = "fix" + "".join("_" + v for v in fix_env.values())
        with refs_for_env(fix_env):
            code, log = run([PY, os.path.join(KIT, "tools", "cycle.py"), generator, "--mode", "final", "--json", "--label", fix_label],
                            dict(os.environ, **fix_env) if fix_env else None)
        gate = None
        for line in log.splitlines():
            if line.startswith("[json] "):
                gate = read_json(os.path.join(ROOT, line[7:].strip()), None)
        can_compare = bool(gate and (gate.get("checks") or {}).get("build") == "PASS"
                           and gate.get("asset") == fix_state["asset"])
        if can_compare:
            diff_cmd = [PY, os.path.join(KIT, "tools", "compare.py"), "diff", fix_state["snapshot"],
                        os.path.join(ROOT, "output", fix_state["asset"])]
            if fix_state.get("box"):
                diff_cmd.append("--gbox=" + fix_state["box"])      # fix --box is in generator coordinates
            diff_code, diff_log = run(diff_cmd)
            compare_status = "FAIL" if diff_code else "PASS"
        else:
            built = (gate or {}).get("asset")
            diff_code = 0
            diff_log = ("NOT_CHECKED: the final build produced %s, expected %s. A generator that picks the asset from an "
                        "environment variable needs --env KEY=VALUE on fix (begin or --finish)." % (built, fix_state["asset"]))
            compare_status = "NOT_CHECKED"
        status = "FAIL" if code == 1 or diff_code or not gate or (gate.get("checks") or {}).get("build") == "FAIL" else "INCOMPLETE" if code == 2 else "PASS"
        gen_hash = digest(generator)
        preview_rel = (gate.get("artifacts") or {}).get("preview") if gate else None
        preview_path = os.path.join(ROOT, preview_rel) if preview_rel else None
        preview_hash = digest(preview_path) if preview_path and os.path.isfile(preview_path) else None
        if state.get("generator_hash") != gen_hash or state.get("reviewed_preview_hash") != preview_hash:
            state["visual_review"] = "NOT_CHECKED"
        if status == "PASS" and compare_status == "NOT_CHECKED":
            status = "INCOMPLETE"                              # a skipped outside-scope comparison is not a pass
            if gate:
                gate["status"] = status
        visual_pending = status == "PASS" and state.get("visual_review") != "PASS"
        if visual_pending:
            attention = photo_attention(gate) if gate else []
            status = "NEEDS_HUMAN_REVIEW" if attention else "INCOMPLETE"
            if gate:
                gate["status"] = status
                gate.setdefault("checks", {})["visual_review"] = "NOT_CHECKED"
                if attention:
                    gate["checks"]["photo_review"] = "NEEDS_HUMAN_REVIEW"
                    gate.setdefault("gate", {}).setdefault("incomplete", []).append("photo_attention=" + "; ".join(attention))
        state["current_stage"] = f"fix:{status}"
        state["generator"] = os.path.relpath(generator, ROOT)
        state["generator_hash"] = gen_hash
        state["current_preview_hash"] = preview_hash
        state["last_gate"] = gate or state.get("last_gate")
        state["next_action"] = next_for(status, os.path.basename(generator), "final")
        if visual_pending:
            state["next_action"] = {"command": review_command(gate),
                                    "reason": "inspect the listed fix artifacts and compare result, then record the review"}
        state.pop("fix", None)
        save_state(state)
        try:
            project_state.sync(state, gate or state.get("last_gate"), "fix")
        except OSError as ex:  # noqa: BLE001
            sys.stderr.write("[state] write failed: %s\n" % ex)
        brief = builder_brief(gate or state.get("last_gate"), status)
        emit({"status": status, "checks": (gate or {}).get("checks", {}),
              "compare": {"status": compare_status, "output": diff_log.splitlines()[-30:]},
              "builder_brief": brief,
              "cycle_output": log.splitlines()[-30:], "next_action": state["next_action"]}, args.json,
             0 if status == "PASS" else 1 if status == "FAIL" else 2)


def main():
    ap = argparse.ArgumentParser(description=__doc__, epilog="All commands require --project <name>. Add --json for one machine-readable result.")
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("doctor", "resume"):
        p = sub.add_parser(name)
        p.add_argument("--json", action="store_true")
        p.set_defaults(fn=globals()[name])
        if name == "resume":
            p.add_argument("--ack", action="store_true",
                           help="mark the listed unanswered requests as handled (after finishing them)")
    p = sub.add_parser("glb-mass")
    p.add_argument("--json", action="store_true")
    p.add_argument("glb_args", nargs=argparse.REMAINDER)
    p.set_defaults(fn=glb_mass)
    p = sub.add_parser("photos")
    p.add_argument("--json", action="store_true")
    p.add_argument("--page", type=int, default=0)
    p.add_argument("--page-size", type=int, default=16)
    p.set_defaults(fn=photos)
    p = sub.add_parser("evidence")
    p.add_argument("--json", action="store_true")
    p.add_argument("evidence_args", nargs=argparse.REMAINDER)
    p.set_defaults(fn=evidence)
    p = sub.add_parser("probe", help="photo pixel -> model face, material and coordinate (read-only)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--shot", required=True, help="photo name in photos/, e.g. 101_side5.png")
    p.add_argument("--frame", required=True, help="scan frame json, e.g. work/frame_101.json (104: work/frame_104_gen.json)")
    p.add_argument("--px", action="append", default=[], help="X,Y pixel in the original photo (repeatable)")
    p.add_argument("--frac", action="append", default=[], help="FX,FY as fractions of width and height (repeatable)")
    p.add_argument("--asset", default="")
    p.add_argument("--meta", default="")
    p.set_defaults(fn=probe)
    p = sub.add_parser("colordiff", help="photo colour vs model material mismatches (read-only)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--shot", required=True, help="photo name in photos/, e.g. 103_side15.png")
    p.add_argument("--frame", required=True, help="scan frame json, e.g. work/frame_103.json")
    p.add_argument("--color", default="tan", choices=("tan", "white", "dark", "bluegrey"))
    p.add_argument("--rows", type=int, default=50, help="sample a pixel row every N px")
    p.add_argument("--min-run", type=int, default=4, help="minimum colour run width in px")
    p.add_argument("--min-hits", type=int, default=3, help="hide mismatch groups with fewer hits")
    p.add_argument("--asset", default="")
    p.add_argument("--meta", default="")
    p.set_defaults(fn=colordiff)
    p = sub.add_parser("observe")
    p.add_argument("--json", action="store_true")
    p.add_argument("--photo", required=True)
    p.add_argument("--side", default="")
    p.add_argument("--note", required=True)
    p.set_defaults(fn=observe)
    p = sub.add_parser("review")
    p.add_argument("--json", action="store_true")
    p.add_argument("--status", choices=("PASS", "FAIL", "NEEDS_HUMAN_REVIEW"), required=True)
    p.add_argument("--note", required=True)
    p.add_argument("--artifact", action="append", default=[])
    p.add_argument("--asset", default="", help="review this asset's saved state (exact name or unique substring); default = last run")
    p.set_defaults(fn=review)
    p = sub.add_parser("assets", help="status of every asset that has been through a cycle (work/assets/)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=assets)
    p = sub.add_parser("cycle")
    p.add_argument("--json", action="store_true")
    p.add_argument("--brief", action="store_true")
    p.add_argument("--generator", required=True)
    p.add_argument("--mode", choices=("quick", "visual", "final"), default="quick")
    p.add_argument("--label", default="")
    p.add_argument("--jsonl", help="append one compact record per run to this file (relative paths are inside the project)")
    p.add_argument("--env", action="append", default=[], metavar="KEY=VALUE", help="environment variable for the generator (repeatable)")
    p.add_argument("--variants", default="", metavar="KEY=a,b,c",
                   help="run the gate once per value of an environment variable the generator reads, e.g. TOWER=L,I,M; labels get _<value>")
    p.set_defaults(fn=normalized_cycle)
    p = sub.add_parser("fix")
    p.add_argument("--json", action="store_true")
    p.add_argument("--generator", required=True)
    p.add_argument("--request", default="")
    p.add_argument("--asset", default="")
    p.add_argument("--box", default="", help="x0,x1,y0,y1,z0,z1 in generator coordinates (the numbers in the generator code)")
    p.add_argument("--finish", action="store_true")
    p.add_argument("--cancel", action="store_true", help="close an open fix without finishing it (the Stop hook blocks while one is open)")
    p.add_argument("--env", action="append", default=[], metavar="KEY=VALUE",
                   help="environment variable for the generator, e.g. ASSET=D108 (saved at begin, reused by --finish)")
    p.set_defaults(fn=fix)
    args = ap.parse_args()
    if args.cmd == "fix" and not args.finish and not args.cancel and not args.request:
        ap.error("fix requires --request")
    args.fn(args)


if __name__ == "__main__":
    main()
