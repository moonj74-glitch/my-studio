import copy
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mix_plan_import as importer

DEMO = importer.BASELINE / "demo" / "demo-package"


def digest_tree(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


class MixPlanImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.package = self.root / "selected"
        shutil.copytree(DEMO, self.package)
        self.plan = self.root / "plan.json"
        self.model = importer.mp.MixPlanModel()
        self.assertTrue(self.model.select_package(self.package)["ok"])
        self.assertTrue(self.model.set_gain("tone", -7.5)["ok"])
        self.assertTrue(self.model.set_pan("tone", 0.6)["ok"])
        self.assertTrue(self.model.set_mute("silence", False)["ok"])
        self.assertTrue(self.model.export_plan(self.plan)["ok"])
        self.plan_data = json.loads(self.plan.read_text(encoding="utf-8"))
        self.before = digest_tree(self.package)

    def tearDown(self):
        self.temp.cleanup()

    def modified_plan(self, change):
        data = copy.deepcopy(self.plan_data)
        change(data)
        path = self.root / "changed.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_roundtrip_existing_plan_is_read_only(self):
        plan_bytes = self.plan.read_bytes()
        restored = importer.load_mix_plan(self.package, self.plan)
        self.assertEqual(restored.draft_rows(), self.model.draft_rows())
        self.assertTrue(restored.is_dirty())
        self.assertEqual(restored.original_values("tone")["gain_db"], -3.0)
        self.assertEqual(restored.draft_values("tone")["gain_db"], -7.5)
        self.assertEqual(self.before, digest_tree(self.package))
        self.assertEqual(plan_bytes, self.plan.read_bytes())
        self.assertTrue(restored.reset_all()["ok"])
        self.assertFalse(restored.is_dirty())
        self.assertTrue(self.model.is_dirty())

    def test_relocated_explicit_package_accepts_same_identity(self):
        relocated = self.root / "relocated"
        shutil.copytree(self.package, relocated)
        self.assertEqual(self.model.draft_rows(),
                         importer.load_mix_plan(relocated, self.plan).draft_rows())

    def test_wrong_manifest_and_mismatched_track_identity(self):
        wrong = self.modified_plan(lambda data: data.update(reviewed_manifest_sha256="0" * 64))
        with self.assertRaisesRegex(importer.PlanImportError, "different session"):
            importer.load_mix_plan(self.package, wrong)
        wrong = self.modified_plan(lambda data: data["tracks"][0].update(name="Other"))
        with self.assertRaisesRegex(importer.PlanImportError, "track identity"):
            importer.load_mix_plan(self.package, wrong)
        self.assertEqual(self.before, digest_tree(self.package))

    def test_malformed_incomplete_duplicate_and_wrong_version(self):
        for change in [
            lambda data: data.update(version=2),
            lambda data: data["tracks"].pop(),
            lambda data: data["tracks"][1].update(row=0),
            lambda data: data["tracks"][0]["draft"].pop("pan"),
            lambda data: data["tracks"][0]["original"].update(gain_db=False),
        ]:
            with self.subTest(change=change):
                with self.assertRaises(importer.PlanImportError):
                    importer.load_mix_plan(self.package, self.modified_plan(change))
        broken = self.root / "broken.json"
        broken.write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(importer.PlanImportError, "Unable to read"):
            importer.load_mix_plan(self.package, broken)

    def test_invalid_values_do_not_change_existing_model(self):
        previous = self.model.draft_rows()
        invalid = self.modified_plan(lambda data: data["tracks"][0]["draft"].update(gain_db=99))
        with self.assertRaisesRegex(importer.PlanImportError, "Invalid gain_db"):
            importer.load_mix_plan(self.package, invalid)
        invalid = self.modified_plan(lambda data: data["tracks"][0]["draft"].update(mute=1))
        with self.assertRaisesRegex(importer.PlanImportError, "Invalid mute"):
            importer.load_mix_plan(self.package, invalid)
        self.assertEqual(previous, self.model.draft_rows())
        self.assertEqual(self.before, digest_tree(self.package))

    def test_source_revalidation_refuses_changed_session(self):
        manifest_path = self.package / "session-manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["tempo_bpm"] = 110
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(importer.PlanImportError, "different session"):
            importer.load_mix_plan(self.package, self.plan)

    def test_source_changed_at_end_of_import(self):
        original = importer.mp.sp.load_validated_summary
        calls = 0

        def revise_at_revalidation(path):
            nonlocal calls
            calls += 1
            if calls == 2:
                manifest_path = self.package / "session-manifest.json"
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
                data["tempo_bpm"] = 110
                manifest_path.write_text(json.dumps(data), encoding="utf-8")
            return original(path)

        with patch.object(importer.mp.sp, "load_validated_summary", side_effect=revise_at_revalidation):
            with self.assertRaisesRegex(importer.PlanImportError, "changed while opening"):
                importer.load_mix_plan(self.package, self.plan)

    def test_no_forged_changed_status(self):
        invalid = self.modified_plan(lambda data: data["tracks"][0].update(changed=False))
        with self.assertRaisesRegex(importer.PlanImportError, "changed flag"):
            importer.load_mix_plan(self.package, invalid)


if __name__ == "__main__":
    unittest.main(verbosity=2)

