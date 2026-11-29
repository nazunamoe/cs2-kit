"""Detect the window, band and entrance regressions seen during A-type modelling."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asset_preview import file_key, load_mesh
from asset_validate import validate_project


class ModellingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for folder in ("Source", "Preview", "Documentation", "Deliverables/CS2Import/TowolA"):
            (self.root / folder).mkdir(parents=True)
        self.config = {
            "asset": "TowolA", "validation": {"profile": "towol-a"},
            "geometry": {"floors": 25, "body_height": 70, "building_width": 27,
                         "atlas_width": 864, "atlas_bottom": 1766, "floor_pixels": 70,
                         "stair_bay_pixels": 104, "stair_center_x": 0,
                         "stair_window": [10, 94, 15, 49, 3], "stair_offset_pixels": 35,
                         "stair_slope_bottom": 12.15, "stair_slope_top": 12.65,
                         "entrance_roof_top": 3.86, "balcony_slabs": False},
            "appearance": {"balcony_band": False, "balcony_paint": "#817e89"}}
        (self.root / "Source/asset.json").write_text(json.dumps(self.config))
        Image.new("RGB", (2048, 2048), "#817e89").save(
            self.root / "Deliverables/CS2Import/TowolA/TowolA_BaseColor.png")
        self.windows = []
        for left, right in ((-1.25, -.67), (-.62, .62), (.67, 1.25)):
            a, b = [left, -6.72, 2.32], [right, -6.72, 2.32]
            c, d = [right, -6.72, 3.52], [left, -6.72, 3.52]
            self.windows.extend([[[a, b, c], [[0, 0], [1, 0], [1, 1]]],
                                 [[a, c, d], [[0, 0], [1, 1], [0, 1]]]])
        faces = [
            [[[-1.625, -6.95, 12.15], [1.625, -6.95, 12.15], [1.625, -6.6, 12.65]], [[0, 0]] * 3],
            [[[-1.95, -9.13, 3.86], [1.88, -9.13, 3.86], [1.88, -6.59, 3.86]], [[0, 0]] * 3]]
        for suffix in ("", "_LOD1", "_LOD2"):
            name = "TowolA" + suffix
            (self.root / "Preview" / f"{name}.json").write_text(json.dumps(faces))
            (self.root / "Preview" / f"{name}_Win.json").write_text(json.dumps(self.windows))

    def test_consistent_dimensions_pass_and_one_narrow_opening_fails(self):
        validate_project(self.root)
        for face, uv in self.windows:
            for point in face:
                point[0] *= .8
        (self.root / "Preview/TowolA_Win.json").write_text(json.dumps(self.windows))
        with self.assertRaisesRegex(ValueError, "uniform stairwell windows"):
            validate_project(self.root)

    def test_small_glazing_height_shift_is_detected(self):
        for face, uv in self.windows:
            for point in face:
                point[2] += .1
        (self.root / "Preview/TowolA_Win.json").write_text(json.dumps(self.windows))
        with self.assertRaisesRegex(ValueError, "half-storey alignment"):
            validate_project(self.root)

    def test_reintroduced_texture_band_is_detected(self):
        path = self.root / "Deliverables/CS2Import/TowolA/TowolA_BaseColor.png"
        with Image.open(path) as source:
            image = source.copy()
        image.putpixel((160, 1766 - 2 * 70 + 66), (182, 178, 183))
        image.save(path)
        with self.assertRaisesRegex(ValueError, "no balcony texture bands"):
            validate_project(self.root)

    def test_low_entrance_roof_is_detected(self):
        self.config["geometry"]["entrance_roof_top"] = 3.46
        (self.root / "Source/asset.json").write_text(json.dumps(self.config))
        with self.assertRaisesRegex(ValueError, "entrance covers lowest"):
            validate_project(self.root)

    def test_half_storey_requirement_survives_a_setting_change(self):
        self.config["geometry"]["stair_offset_pixels"] = 0
        (self.root / "Source/asset.json").write_text(json.dumps(self.config))
        with self.assertRaisesRegex(ValueError, "half-storey stairwell offset"):
            validate_project(self.root)

    def test_mesh_cache_invalidates_after_file_edit(self):
        path = self.root / "Preview/TowolA.json"
        first = load_mesh(*file_key(path))
        faces = json.loads(path.read_text())
        faces[0][0][0][0] = -1.5
        path.write_text(json.dumps(faces))
        second = load_mesh(*file_key(path))
        self.assertIsNot(first, second)
        self.assertEqual(second[0][0, 0, 0], -1.5)


if __name__ == "__main__":
    unittest.main()
