"""Build once after editing, then render one detail or the full project preview."""
import argparse
import ast
from pathlib import Path
import subprocess
import sys
import tempfile



def run_stage(label, command, cwd):
    with tempfile.TemporaryFile() as log:
        result = subprocess.run(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            log.seek(max(0, log.tell() - 3000))
            tail = log.read().decode("utf-8", errors="replace").splitlines()[-10:]
            raise SystemExit(label + " failed\n" + "\n".join(tail))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="version folder containing Source")
    parser.add_argument("--view", choices=("none", "front", "windows", "entrance", "roof", "night", "full"), default="none")
    parser.add_argument("--preview-only", action="store_true", help="use the last exported meshes and textures")
    parser.add_argument("--validate", action="store_true", help="check existing exports and modelling regressions")
    parser.add_argument("--symbol", metavar="NAME", help="show only this function from Source/build.py and exit")
    args = parser.parse_args()
    root = args.project.resolve()
    source = root / "Source"
    build = source / "build.py"
    if not build.is_file():
        parser.error(f"Missing {build}")
    if args.symbol:
        code = build.read_text(encoding="utf-8-sig")
        for node in ast.walk(ast.parse(code)):
            if isinstance(node, ast.FunctionDef) and node.name == args.symbol:
                print(ast.get_source_segment(code, node))
                return
        parser.error(f"Unknown build function {args.symbol}")
    if args.validate:
        from asset_config import output_folder
        from asset_preview import validate_outputs
        from asset_validate import validate_project
        validate_outputs(root, output_folder(root))
        results = validate_project(root)
        print("OK", len(results), "checks")
        return
    if not args.preview_only:
        with tempfile.TemporaryDirectory() as work:
            run_stage("build", [sys.executable, build], work)
            run_stage("export", ["blender", "-b", "--python-exit-code", "1", "-P", source / "export.py"], work)
    if args.view == "full":
        run_stage("preview", [sys.executable, source / "preview.py"], root)
        print("OK", root / "Preview")
        return
    from asset_preview import render, validate_outputs

    outputs = [p for p in (root / "Deliverables" / "CS2Import").iterdir()
               if p.is_dir() and (p / (p.name + ".fbx")).is_file()]
    if len(outputs) != 1:
        parser.error("Expected one exported building in Deliverables/CS2Import")
    out, = outputs
    # Camera presets for the current 114 building, in model coordinates.
    views = {
        "front": (0, 0, (0, 0, 36), 6, 340, 490),
        "night": (12, 5, (0, 0, 36), 6, 340, 490),
        "entrance": (13, 6, (0, -8, 2.4), 30, 800, 240),
        "windows": (8, 5, (0, -7, 35), 28, 800, 260),
        "roof": (-45, 38, (0, 0, 70), 18, 640, 380),
    }
    if not args.preview_only:
        validate_outputs(root, out)
        from asset_validate import validate_project
        validate_project(root)
    if args.view == "none":
        print("OK", out)
        return
    image = render(root, out, out.name, *views[args.view], night=args.view == "night")
    target = root / "Preview" / ("Detail-night-estimate.png" if args.view == "night" else f"Detail-{args.view}.png")
    image.save(target)
    print("OK", target)


if __name__ == "__main__":
    main()
