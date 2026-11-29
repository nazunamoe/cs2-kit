"""Build, inspect, validate or rename one asset project."""
import argparse
import ast
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import time

from asset_config import load_config, output_folder, validate_name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="project folder containing Source")
    parser.add_argument("--view", default="none", help="none, full, or a configured camera name")
    parser.add_argument("--preview-only", action="store_true", help="render existing, current exports")
    parser.add_argument("--force", action="store_true", help="rebuild even when inputs are unchanged")
    parser.add_argument("--json", action="store_true", help="print one compact JSON result")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--status", action="store_true", help="show changed inputs, preview freshness and last timings")
    actions.add_argument("--validate", action="store_true", help="verify exports and modelling regressions")
    actions.add_argument("--symbol", metavar="NAME", help="show one generator function")
    actions.add_argument("--rename", metavar="NAME", help="rename asset files and internal IDs, then rebuild")
    args = parser.parse_args()
    root = args.project.resolve()
    build = root / "Source" / "build.py"
    if not build.is_file():
        parser.error(f"Missing {build}")
    if args.symbol:
        code = build.read_text(encoding="utf-8-sig")
        for node in ast.walk(ast.parse(code)):
            if isinstance(node, ast.FunctionDef) and node.name == args.symbol:
                print(ast.get_source_segment(code, node))
                return 0
        parser.error(f"Unknown build function {args.symbol}")

    from asset_pipeline import build_project, project_lock, project_status
    start = time.perf_counter()
    try:
        config = load_config(root)
        if args.rename:
            validate_name(args.rename)
            if args.preview_only:
                parser.error("--rename requires a normal build")
        if args.view not in ("none", "full") and args.view not in config.get("views", {}):
            parser.error(f"Unknown view {args.view}")
        if args.status:
            result = project_status(root)
        elif args.validate:
            from asset_preview import validate_outputs
            from asset_validate import validate_project
            with project_lock(root):
                status = project_status(root)
                if status["build_id"] and (not status["exports_match"] or any(
                    key in status["changed"] for key in ("geometry", "textures", "export")
                )):
                    raise ValueError("Exports or their inputs changed. Rebuild before validation")
                validate_outputs(root, output_folder(root), record=False)
                checks = validate_project(root)
            result = {"asset": config["asset"], "passed": sum(c["status"] == "passed" for c in checks),
                      "pending": sum(c["status"] == "pending" for c in checks)}
        else:
            if args.json:
                with redirect_stdout(io.StringIO()):
                    build_project(root, args.view, args.preview_only, args.force, args.rename)
            else:
                build_project(root, args.view, args.preview_only, args.force, args.rename)
            result = project_status(root)
        result["elapsed_seconds"] = round(time.perf_counter() - start, 3)
        if args.json:
            print(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
        else:
            print(json.dumps(result, ensure_ascii=True, indent=2))
        return 0
    except (ValueError, RuntimeError, OSError, KeyError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
