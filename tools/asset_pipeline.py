"""Incremental asset builds with process locking and rollback on publication failure."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from asset_config import load_config, output_folder, validate_name


TOOLS = Path(__file__).resolve().parent
STATE_NAME = "build-state.json"
FOLDERS = ("Source", "Deliverables", "Preview", "Documentation")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_state(root):
    path = Path(root) / "Documentation" / STATE_NAME
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def input_keys(root):
    root = Path(root)
    config = load_config(root)
    sources = {p.name: file_hash(p) for p in sorted((root / "Source").glob("*.py"))
               if p.name not in ("export.py", "preview.py")}
    shared = file_hash(TOOLS / "asset_config.py")
    geometry = digest([sources, shared, config.get("asset"), config.get("geometry")])
    texture_geometry = config.get("geometry", {})
    texture_fields = config.get("build", {}).get("texture_geometry")
    if texture_fields is not None:
        texture_geometry = {name: texture_geometry[name] for name in texture_fields}
    textures = digest([sources, shared, config.get("asset"), texture_geometry, config.get("appearance")])
    export = digest([geometry, file_hash(root / "Source" / "export.py"), file_hash(TOOLS / "asset_export.py")])
    preview = digest([config.get("views"), file_hash(root / "Source" / "preview.py"), file_hash(TOOLS / "asset_preview.py")])
    validation = digest([config.get("validation"), file_hash(TOOLS / "asset_validate.py")])
    return {"geometry": geometry, "textures": textures, "export": export, "preview": preview, "validation": validation}


def output_hashes(root):
    root = Path(root)
    paths = list(output_folder(root).glob("*"))
    paths += list((root / "Preview").glob("*.json"))
    paths += list((root / "Preview").glob("*_NightEstimate.png"))
    paths += [p for p in (root / "Source").glob("*.json") if p.name != "asset.json"]
    paths += list((root / "Source").glob("*.blend"))
    return {str(p.relative_to(root)): file_hash(p) for p in sorted(paths) if p.is_file()}


@contextmanager
def project_lock(root):
    # OS locks are released on process exit, including crashes. The file is retained.
    path = Path(root) / ".asset-build.lock"
    handle = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT), "r+b")
    try:
        if path.stat().st_size == 0:
            handle.write(b" ")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError(f"Another build is running for {root}") from error
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


def run_stage(label, command, cwd, log_folder, environment=None):
    start = time.perf_counter()
    log_folder.mkdir(parents=True, exist_ok=True)
    log_path = log_folder / f"{label}.log"
    with log_path.open("w", encoding="utf-8") as log:
        result = subprocess.run(command, cwd=cwd, env=environment, stdout=log, stderr=subprocess.STDOUT)
    elapsed = round(time.perf_counter() - start, 3)
    if result.returncode:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        # Blender appends shutdown messages after the exception. Retain the traceback.
        traceback = next((i for i, line in enumerate(lines) if line.startswith("Traceback")), None)
        excerpt = lines[traceback:traceback + 24] if traceback is not None else lines[-16:]
        raise RuntimeError(f"{label} failed, log {log_path}\n" + "\n".join(excerpt))
    print(f"{label} {elapsed:.3f}s", flush=True)
    return elapsed


def rename_asset(root, name):
    validate_name(name)
    config = load_config(root)
    old = config["asset"]
    if name == old:
        return
    paths = [path for folder in FOLDERS for path in (Path(root) / folder).rglob("*")]
    for path in paths:
        if old in path.name and path.with_name(path.name.replace(old, name)).exists():
            raise ValueError(f"Rename would overwrite {path.with_name(path.name.replace(old, name))}")
    for path in sorted(paths, key=lambda p: len(p.parts), reverse=True):
        if path.is_file() and path.suffix in (".py", ".json", ".md"):
            path.write_text(path.read_text(encoding="utf-8-sig").replace(old, name), encoding="utf-8")
        if old in path.name:
            path.rename(path.with_name(path.name.replace(old, name)))
    config["asset"] = name
    (Path(root) / "Source" / "asset.json").write_text(json.dumps(config, indent=2), encoding="utf-8")


def publish(stage, root):
    """Replace generated folders, restoring every previous folder if a move fails."""
    stage, root = Path(stage).resolve(), Path(root).resolve()
    backup = stage.parent / "previous"
    backup.mkdir()
    moved = []
    installed = []
    try:
        for folder in FOLDERS:
            target = root / folder
            if target.exists():
                target.rename(backup / folder)
                moved.append(folder)
            (stage / folder).rename(target)
            installed.append(folder)
    except PermissionError:
        if not moved and not installed:
            publish_files(stage, root, backup)
            return
        restore_folders(stage, root, backup, installed, moved)
        raise
    except BaseException:
        restore_folders(stage, root, backup, installed, moved)
        raise


def restore_folders(stage, root, backup, installed, moved):
    try:
        for folder in reversed(installed):
            (root / folder).rename(stage / folder)
        for folder in reversed(moved):
            (backup / folder).rename(root / folder)
    except BaseException:
        (stage.parent / "KEEP_RECOVERY").touch()
        raise RuntimeError(f"Could not restore all folders. Recovery files retained at {stage.parent}")


def publish_files(stage, root, backup):
    """Support existing writable files inside folders without directory-delete rights."""
    def files(parent):
        return {path.relative_to(parent): path for folder in FOLDERS
                for path in (parent / folder).rglob("*")
                if path.is_file() and "__pycache__" not in path.parts and not path.name.endswith(".blend@")}

    previous, generated = files(root), files(stage)
    changed = [name for name, path in generated.items()
               if name not in previous or file_hash(path) != file_hash(previous[name])]
    removed = previous.keys() - generated.keys()
    # Create all backups before touching live files. Preserve existing ACLs on writes.
    backed_up = (set(changed) & previous.keys()) | removed
    for name in backed_up:
        target = backup / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(previous[name], target)
    touched = []
    created_directories = []
    try:
        for name in changed:
            target = root / name
            missing = []
            parent = target.parent
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for parent in reversed(missing):
                parent.mkdir()
                created_directories.append(parent)
            touched.append(name)
            shutil.copyfile(generated[name], target)
        for name in removed:
            (root / name).unlink()
    except BaseException:
        try:
            for name in set(touched) | removed:
                target = root / name
                if name in previous:
                    shutil.copyfile(backup / name, target)
                else:
                    target.unlink(missing_ok=True)
            for directory in reversed(created_directories):
                directory.rmdir()
        except BaseException:
            (stage.parent / "KEEP_RECOVERY").touch()
            raise RuntimeError(f"Could not restore all files. Recovery files retained at {stage.parent}")
        raise


@contextmanager
def build_workspace(root):
    temporary = Path(tempfile.mkdtemp(prefix=".asset-stage-", dir=Path(root).parent))
    try:
        yield temporary
    finally:
        if not (temporary / "KEEP_RECOVERY").exists():
            shutil.rmtree(temporary)


def preview_is_current(root, state, path, keys=None):
    root, path = Path(root), Path(path)
    keys = keys or input_keys(root)
    record = state.get("previews", {}).get(path.name, {})
    return (path.is_file() and record.get("build_id") == state.get("build_id")
            and record.get("recipe") == keys["preview"]
            and record.get("sha256") == file_hash(path))


def project_status(root):
    root = Path(root)
    config, keys, state = load_config(root), input_keys(root), read_state(root)
    changed = [key for key, value in keys.items() if state.get("keys", {}).get(key) != value]
    exports_match = bool(state.get("outputs")) and state["outputs"] == output_hashes(root)
    stale = [name for name in state.get("previews", {})
             if not preview_is_current(root, state, root / "Preview" / name, keys)]
    return {"asset": config["asset"], "build_id": state.get("build_id"), "changed": changed,
            "exports_match": exports_match, "stale_previews": stale,
            "tracked_previews": len(state.get("previews", {})), "timings": state.get("timings", {})}


def render_view(root, view, config):
    from asset_preview import render
    name = "Detail-night-estimate.png" if view == "night" else f"Detail-{view}.png"
    target = Path(root) / "Preview" / name
    image = render(root, output_folder(root, config), config["asset"], *config["views"][view], night=view == "night")
    image.save(target)
    return target


def build_project(root, view="none", preview_only=False, force=False, rename=None):
    from asset_preview import validate_outputs
    from asset_validate import validate_project

    root = Path(root).resolve()
    with project_lock(root):
        initial_keys = input_keys(root)
        old_state = read_state(root)
        config = load_config(root)
        changed = {key: (force and not preview_only) or old_state.get("keys", {}).get(key) != value
                   for key, value in initial_keys.items()}
        artifacts_changed = old_state.get("outputs", {}) != output_hashes(root)
        if artifacts_changed or not old_state:
            changed.update(geometry=True, textures=True, export=True)
        if rename and rename != config["asset"]:
            validate_name(rename)
            changed.update(geometry=True, textures=True, export=True, preview=True)
        if preview_only and (changed["geometry"] or changed["textures"] or changed["export"]) and old_state:
            raise ValueError("Exports are stale. Run a normal build before --preview-only")

        needs_preview = view != "none"
        if view == "full":
            names = old_state.get("full_previews", [])
            needs_preview = force or not names or any(
                not preview_is_current(root, old_state, root / "Preview" / name, initial_keys) for name in names)
        elif view != "none":
            name = "Detail-night-estimate.png" if view == "night" else f"Detail-{view}.png"
            needs_preview = force or not preview_is_current(root, old_state, root / "Preview" / name, initial_keys)
        rebuild = not preview_only and any(changed[key] for key in ("geometry", "textures", "export", "validation"))
        needs_preview |= rebuild and view != "none"
        if not rebuild and not needs_preview:
            print("UP TO DATE", config["asset"])
            return old_state

        logs = root / ".asset-logs"
        with build_workspace(root) as temporary:
            stage = temporary / "project"
            stage.mkdir()
            for folder in FOLDERS:
                if (root / folder).exists():
                    shutil.copytree(root / folder, stage / folder,
                                    ignore=shutil.ignore_patterns("__pycache__", "*.blend@"))
                else:
                    (stage / folder).mkdir()
            if rename:
                rename_asset(stage, rename)
            config, keys = load_config(stage), input_keys(stage)
            timings = {}
            environment = os.environ.copy()
            environment["PYTHONIOENCODING"] = "utf-8"
            if rebuild:
                generate = changed["geometry"] or changed["textures"]
                if generate:
                    partial = config.get("build", {}).get("partial", False)
                    mode = "all"
                    if partial and changed["geometry"] != changed["textures"]:
                        mode = "geometry" if changed["geometry"] else "textures"
                    environment["ASSET_BUILD_STAGE"] = mode
                    timings["generate"] = run_stage("generate", [sys.executable, stage / "Source" / "build.py"],
                                                    stage, logs, environment)
                if changed["geometry"] or changed["export"]:
                    timings["export"] = run_stage("export", ["blender", "-b", "--factory-startup", "--python-exit-code", "1",
                                                            "-P", stage / "Source" / "export.py"], stage, logs, environment)
                validate_outputs(stage, output_folder(stage))
                results = validate_project(stage)
                print(f"validate {sum(result['status'] == 'passed' for result in results)} passed", flush=True)
            else:
                validate_outputs(stage, output_folder(stage), record=False)

            before = {p.name: p.stat().st_mtime_ns for p in (stage / "Preview").glob("*.png")}
            if needs_preview:
                if view == "full":
                    timings["preview"] = run_stage("preview", [sys.executable, stage / "Source" / "preview.py"],
                                                   stage, logs, environment)
                else:
                    start = time.perf_counter()
                    render_view(stage, view, config)
                    timings["preview"] = round(time.perf_counter() - start, 3)
            outputs = output_hashes(stage)
            build_id = digest(outputs)[:16]
            state = {"keys": keys if not preview_only else old_state.get("keys", {}), "outputs": outputs,
                     "build_id": build_id, "timings": timings,
                     "previews": {name: record for name, record in old_state.get("previews", {}).items()
                                  if (stage / "Preview" / name).exists()},
                     "full_previews": old_state.get("full_previews", [])}
            rendered = []
            for path in (stage / "Preview").glob("*.png"):
                if before.get(path.name) != path.stat().st_mtime_ns:
                    state["previews"][path.name] = {"build_id": build_id, "recipe": keys["preview"], "sha256": file_hash(path)}
                    rendered.append(path.name)
            if view == "full" and needs_preview:
                state["full_previews"] = rendered
            (stage / "Documentation" / STATE_NAME).write_text(json.dumps(state, indent=2), encoding="utf-8")
            # Do not overwrite an editor change that happened while the build ran.
            if input_keys(root) != initial_keys:
                raise RuntimeError("Project inputs changed during the build. Outputs were not published")
            publish(stage, root)
            print("OK", config["asset"], build_id)
            return state
