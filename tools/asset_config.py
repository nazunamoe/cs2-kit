"""Project settings shared by generators, exporters and preview tools."""
import ast
import json
import re
from pathlib import Path


DEFAULT_VIEWS = {
    "front": [0, 0, [0, 0, 36], 6, 340, 490],
    "night": [12, 5, [0, 0, 36], 6, 340, 490],
    "entrance": [13, 6, [0, -8, 2.4], 30, 800, 240],
    "windows": [8, 5, [0, -7, 35], 28, 800, 260],
    "roof": [-45, 38, [0, 0, 70], 18, 640, 380],
}


def validate_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Z][A-Za-z0-9]*", name):
        raise ValueError("Asset name must be PascalCase letters and digits")
    if re.search(r"V\d{3}$", name):
        raise ValueError("Version suffixes are disabled for this workspace")
    return name


def load_config(root):
    path = Path(root) / "Source" / "asset.json"
    if path.is_file():
        config = json.loads(path.read_text(encoding="utf-8-sig"))
        validate_name(config["asset"])
        return config
    # Existing projects can keep their original scripts until migrated.
    tree = ast.parse((Path(root) / "Source" / "build.py").read_text(encoding="utf-8-sig"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "ASSET" for target in node.targets
        ):
            return {"asset": ast.literal_eval(node.value), "views": DEFAULT_VIEWS}
    raise ValueError("Missing Source/asset.json and literal ASSET in Source/build.py")


def output_folder(root, config=None):
    config = config or load_config(root)
    return Path(root) / "Deliverables" / "CS2Import" / config["asset"]
