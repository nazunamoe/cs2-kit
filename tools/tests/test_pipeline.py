"""Regression coverage for publication failures, locks and preview freshness."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asset_config import validate_name
from asset_pipeline import FOLDERS, file_hash, preview_is_current, project_lock, publish


class PipelineTests(unittest.TestCase):
    def test_file_publication_handles_directory_permissions_and_restores_failed_writes(self):
        for fail_copy in (False, True):
            with self.subTest(fail_copy=fail_copy), tempfile.TemporaryDirectory() as temporary:
                base = Path(temporary)
                root, stage = base / "live", base / "stage" / "project"
                for parent, content in ((root, "old"), (stage, "new")):
                    for folder in FOLDERS:
                        (parent / folder).mkdir(parents=True)
                        (parent / folder / "marker").write_text(content)
                rename, copy = Path.rename, shutil.copyfile

                def deny_directory_move(path, target):
                    if path == root / "Source":
                        raise PermissionError("directory delete denied")
                    return rename(path, target)

                def copy_with_failure(source, target, **kwargs):
                    if fail_copy and Path(source) == stage / "Preview" / "marker":
                        Path(target).write_text("partial write")
                        raise OSError("failed during write")
                    return copy(source, target, **kwargs)

                with patch.object(Path, "rename", deny_directory_move), patch.object(shutil, "copyfile", copy_with_failure):
                    if fail_copy:
                        with self.assertRaisesRegex(OSError, "failed during write"):
                            publish(stage, root)
                    else:
                        publish(stage, root)
                for folder in FOLDERS:
                    self.assertEqual((root / folder / "marker").read_text(), "old" if fail_copy else "new")

    def test_failed_publication_restores_every_previous_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root, stage = base / "live", base / "stage" / "project"
            for parent, content in ((root, "old"), (stage, "new")):
                for folder in FOLDERS:
                    (parent / folder).mkdir(parents=True)
                    (parent / folder / "marker").write_text(content)
            original = Path.rename

            def fail_on_preview(path, target):
                if path == stage / "Preview":
                    raise PermissionError("simulated publication failure")
                return original(path, target)

            with patch.object(Path, "rename", fail_on_preview):
                with self.assertRaises(PermissionError):
                    publish(stage, root)
            for folder in FOLDERS:
                self.assertEqual((root / folder / "marker").read_text(), "old")

    def test_lock_rejects_concurrent_writer_and_releases_after_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(ValueError, "build failure"):
                with project_lock(root):
                    with self.assertRaisesRegex(RuntimeError, "Another build"):
                        with project_lock(root):
                            self.fail("second writer acquired the lock")
                    raise ValueError("build failure")
            with project_lock(root):
                pass

    def test_preview_becomes_stale_after_build_recipe_or_image_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "frame.png"
            path.write_bytes(b"first image")
            state = {"build_id": "first", "previews": {
                path.name: {"build_id": "first", "recipe": "recipe", "sha256": file_hash(path)}}}
            self.assertTrue(preview_is_current(root, state, path, {"preview": "recipe"}))
            self.assertFalse(preview_is_current(root, state, path, {"preview": "new recipe"}))
            state["build_id"] = "second"
            self.assertFalse(preview_is_current(root, state, path, {"preview": "recipe"}))
            state["build_id"] = "first"
            path.write_bytes(b"edited image")
            self.assertFalse(preview_is_current(root, state, path, {"preview": "recipe"}))

    def test_asset_name_cannot_escape_project_or_add_version_suffix(self):
        for name in ("../Other", "Towol_A", "TowolV003", ""):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_name(name)
        self.assertEqual(validate_name("TowolA"), "TowolA")


if __name__ == "__main__":
    unittest.main()
