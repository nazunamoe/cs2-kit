"""Independent checks of exported triangles, PNGs and retained modelling decisions."""
import json
from pathlib import Path

import numpy as np
from PIL import Image

from asset_config import load_config, output_folder


def validate_project(root):
    root = Path(root)
    config = load_config(root)
    out = output_folder(root, config)
    results = []

    def check(name, condition, evidence):
        results.append({"check": name, "status": "passed" if condition else "failed", "evidence": evidence})

    profile = config.get("validation", {}).get("profile")
    if profile == "towol-a":
        geometry = config["geometry"]
        appearance = config["appearance"]
        left, right, head, foot, panes = geometry["stair_window"]
        bay_width = geometry["stair_bay_pixels"]
        floor_height = geometry["body_height"] / geometry["floors"]
        pixel_height = geometry["floor_pixels"]
        offset = geometry["stair_offset_pixels"]
        check("half-storey stairwell offset", np.isclose(offset, pixel_height / 2),
              "Source/asset.json, stair_offset_pixels / floor_pixels")
        pixel_scale = geometry["building_width"] / geometry["atlas_width"]
        center_x = geometry["stair_center_x"]
        x_low = center_x - bay_width * pixel_scale / 2
        x_high = center_x + bay_width * pixel_scale / 2
        expected_width = (right - left - 4) * pixel_scale
        expected_height = (foot - head - 4) / pixel_height * floor_height
        lowest_top = (2 * pixel_height - offset - head) / pixel_height * floor_height
        check("entrance covers lowest stairwell opening",
              geometry["entrance_roof_top"] > lowest_top + .1,
              "Source/asset.json, entrance roof and lowest window heights")

        for suffix in ("", "_LOD1", "_LOD2"):
            name = config["asset"] + suffix
            mesh_path = root / "Preview" / f"{name}.json"
            faces = json.loads(mesh_path.read_text())
            points = np.asarray([face[0] for face in faces], dtype=float)
            check(f"{name} finite triangles", bool(np.isfinite(points).all()), str(mesh_path.relative_to(root)))
            central = (points[:, :, 0] >= x_low - .001).all(axis=1)
            central &= (points[:, :, 0] <= x_high + .001).all(axis=1)
            central &= (points[:, :, 1] < -6.59).all(axis=1)
            slope = central & (points[:, :, 2].min(axis=1) < geometry["stair_slope_bottom"] + .01)
            slope &= points[:, :, 2].max(axis=1) > geometry["stair_slope_top"] - .01
            check(f"{name} sloped stairwell cap", bool(slope.any()), str(mesh_path.relative_to(root)))
            canopy = np.isclose(points[:, :, 2], geometry["entrance_roof_top"], atol=.001).all(axis=1)
            canopy &= (points[:, :, 1] <= -6.589).all(axis=1)
            check(f"{name} raised entrance roof", bool(canopy.any()), str(mesh_path.relative_to(root)))

            # The separate glazing triangles come from the exported FBX parser.
            window_path = root / "Preview" / f"{name}_Win.json"
            if not window_path.is_file():
                check(f"{name} exported glazing evidence", False, str(window_path.relative_to(root)))
                continue
            windows = json.loads(window_path.read_text())
            groups = {}
            for triangle, uv in windows:
                if all(x_low <= p[0] <= x_high and p[1] < 0 for p in triangle):
                    key = round(min(p[2] for p in triangle), 4)
                    groups.setdefault(key, []).extend(triangle)
            dimensions = []
            alignment = []
            for low, vertices in groups.items():
                array = np.asarray(vertices)
                dimensions.append(np.isclose(np.ptp(array[:, 0]), expected_width, atol=.002)
                                  and np.isclose(np.ptp(array[:, 2]), expected_height, atol=.002))
                # All lit central openings must use the same half-storey phase.
                phase = (low / floor_height + (offset + foot - 2) / pixel_height) % 1
                alignment.append(min(phase, 1 - phase) < .001)
            check(f"{name} uniform stairwell windows", bool(groups) and all(dimensions), str(window_path.relative_to(root)))
            check(f"{name} half-storey alignment", bool(groups) and all(alignment), str(window_path.relative_to(root)))

        # Check the full-resolution export, before lower LOD resampling.
        with Image.open(out / f"{config['asset']}_BaseColor.png") as image:
            pixels = np.asarray(image.convert("RGB"))
        band_clear = True
        if not appearance["balcony_band"]:
            from PIL import ImageColor
            color = ImageColor.getrgb(appearance["balcony_paint"])
            for floor in range(1, geometry["floors"]):
                row = geometry["atlas_bottom"] - (floor + 1) * pixel_height + 66
                for start, end in ((150, 307), (589, 746)):
                    band_clear &= bool((pixels[row, start + 2:end - 2] == color).all())
            check("no balcony texture bands", band_clear, f"Deliverables/CS2Import/{config['asset']}/{config['asset']}_BaseColor.png")
        if not geometry["balcony_slabs"]:
            main = np.asarray([face[0] for face in json.loads(
                (root / "Preview" / f"{config['asset']}.json").read_text())])
            old_slab_plane = np.isclose(main[:, :, 1], -7.78, atol=.0001).all(axis=1)
            check("no added balcony slab fronts", not bool(old_slab_plane.any()), f"Preview/{config['asset']}.json")
    else:
        results.append({"check": "project-specific modelling decisions", "status": "pending",
                        "evidence": "No validation profile configured in Source/asset.json"})

    (root / "Documentation").mkdir(exist_ok=True)
    (root / "Documentation" / "validation.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    failures = [result["check"] for result in results if result["status"] == "failed"]
    if failures:
        raise ValueError("Validation failed: " + ", ".join(failures))
    return results
