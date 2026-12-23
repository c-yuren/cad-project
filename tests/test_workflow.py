import json
import unittest

from openpyxl import load_workbook

from helpers import ProjectCase, box_stl, dxf_file, step_file
from cadrel.common import read_csv, rules


class ReleaseTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.parts(self.printed(), self.laser())
        self.export_printed()
        dxf_file(self.ex / "TST-L-001_panel.dxf")
        self.cli("import")

    def rel(self, name):
        return self.root / "02_release" / name

    def test_first_release_layout_and_lists(self):
        self.release()
        r01 = self.rel("R01")
        for name in ("stl/TST-P-001_A_base.stl", "step/TST-P-001_A_base.step",
                     "laser/TST-L-001_A_panel.dxf", "lists/TST_R01_BOM.csv", "lists/TST_R01_lists.xlsx"):
            self.assertTrue((r01 / name).is_file(), name)
        row = read_csv(r01 / "lists" / "TST_R01_print.csv")[0]
        self.assertEqual((row["料號"], row["數量"], row["層高_mm"]), ("TST-P-001", "2", "0.2"))
        self.assertEqual(row["預估時間_分"], "")
        bom = read_csv(r01 / "lists" / "TST_R01_BOM.csv")
        self.assertEqual([r["項次"] for r in bom], ["1", "2"])
        book = load_workbook(r01 / "lists" / "TST_R01_lists.xlsx")
        self.assertEqual(len(book.sheetnames), 5)
        self.assertIn("王小明", (self.root / "CHANGELOG.md").read_text(encoding="utf-8"))
        self.assertIn("OK", self.cli("verify"))

    def test_release_needs_checklist_and_clean_check(self):
        self.cli("release", "--approved-by", "A", "--reason", "x", expect=2)
        (self.ex / "TST-L-001_panel.dxf").unlink()
        self.assertIn("MISSING_FILE", self.release(expect=2))
        self.assertFalse(self.rel("R01").exists())

    def test_revision_flow_archives_and_reuses(self):
        self.release()
        self.parts(self.printed(rev="B"), self.laser())
        self.assertIn("REEXPORT", self.codes())
        self.export_printed(x=11)
        self.cli("import")
        self.release("加寬")
        self.assertFalse(self.rel("R01").exists())
        self.assertTrue(self.rel("_archive/R01/manifest.json").is_file())
        manifest = json.loads((self.rel("R02") / "manifest.json").read_text(encoding="utf-8"))
        files = {p["id"]: p["files"] for p in manifest["parts"]}
        self.assertEqual(files["TST-L-001"][0]["reused_from"], "R01")
        rework = read_csv(self.rel("R02") / "lists" / "TST_R02_rework.csv")
        self.assertEqual([(r["料號"], r["需製作數量"]) for r in rework], [("TST-P-001", "2")])

    def test_changed_geometry_without_revision_is_blocked(self):
        self.release()
        self.export_printed(x=11)
        self.cli("import")
        self.assertIn("REV_NOT_BUMPED", self.codes())

    def test_reexport_with_only_new_timestamp_is_accepted(self):
        self.release()
        step_file(self.ex / "TST-P-001_base.step", content="[]", stamp="2027-05-05")
        self.cli("import")
        self.assertEqual(self.codes(), set())

    def test_missing_export_reuses_released_file(self):
        self.release()
        for path in self.ex.iterdir():
            path.unlink()
        self.assertEqual(self.codes(), set())

    def test_thickness_change_requires_revision(self):
        self.release()
        self.parts(self.printed(), self.laser(thickness_mm=3.1))
        self.assertIn("PART_CHANGED", self.codes())

    def test_parameter_change_requires_revision(self):
        params = self.root / "params.yaml"
        params.write_text("kerf_compensation: none\nvalues: {fit: 0.2}\n", encoding="utf-8")
        self.parts(self.printed(params=["fit"]), self.laser())
        self.release()
        params.write_text("kerf_compensation: none\nvalues: {fit: 0.3}\n", encoding="utf-8")
        self.assertIn("PARAM_CHANGED", self.codes())

    def test_tampered_release_is_detected(self):
        self.release()
        box_stl(self.rel("R01/stl/TST-P-001_A_base.stl"), x=99)
        self.cli("verify", expect=2)
        self.assertIn("RELEASE_TAMPERED", self.codes())

    def test_lfs_pointer_is_explained(self):
        self.release()
        self.rel("R01/stl/TST-P-001_A_base.stl").write_bytes(
            b"version https://git-lfs.github.com/spec/v1\noid sha256:0\nsize 1\n")
        self.assertIn("git lfs pull", self.cli("verify", expect=2))

    def test_withdraw_forces_new_revision(self):
        self.release()
        self.cli("withdraw", "R01", "--by", "王小明", "--reason", "孔距錯", "--parts", "TST-P-001")
        self.assertTrue(self.rel("R01_WITHDRAWN/WITHDRAWN.yaml").is_file())
        self.assertIn("WITHDRAWN_REV", self.codes())
        self.parts(self.printed(rev="B"), self.laser())
        self.export_printed(x=12)
        self.cli("import")
        self.release("修正孔距")
        self.assertTrue(self.rel("R02").is_dir())
        self.assertTrue(self.rel("_archive/R01_WITHDRAWN").is_dir())

    def test_made_quantities_are_deducted(self):
        made = self.root / "04_production" / "made.csv"
        made.write_text("id,rev,qty\nTST-P-001,A,1\nTST-L-001,A,1\n", encoding="utf-8")
        self.release()
        rework = read_csv(self.rel("R01") / "lists" / "TST_R01_rework.csv")
        self.assertEqual([(r["料號"], r["需製作數量"]) for r in rework], [("TST-P-001", "1")])


class CheckTest(ProjectCase):
    def test_list_columns_are_strings(self):
        for name, columns in rules()["lists"].items():
            self.assertTrue(all(isinstance(v, str) for c in columns for v in c), name)

    def test_stale_source_needs_real_reexport(self):
        source = self.root / "01_design" / "native" / "model.scad"
        source.write_text("cube(1);", encoding="utf-8")
        self.parts(self.printed(source="native/model.scad"))
        self.export_printed()
        self.cli("import")
        self.assertEqual(self.codes(), set())
        source.write_text("cube(2);", encoding="utf-8")
        self.assertIn("STALE_SOURCE", self.codes())
        self.assertIn("未更新", self.cli("import"))
        self.assertIn("STALE_SOURCE", self.codes())
        self.cli("import", "--confirm-unchanged", "TST-P-001_base.stl", "TST-P-001_base.step")
        self.assertEqual(self.codes(), set())

    def test_edited_export_must_be_imported(self):
        self.parts(self.printed())
        self.export_printed()
        self.assertIn("NOT_IMPORTED", self.codes())

    def test_stl_problems(self):
        self.parts(self.printed(expected_size_mm=[10, 20, 5]))
        self.export_printed(drop=1)
        self.cli("import")
        self.assertIn("MESH_OPEN", self.codes())
        self.export_printed(x=300)
        self.cli("import")
        self.assertLessEqual({"TOO_LARGE", "SIZE_MISMATCH"}, self.codes())
        self.export_printed(x=0.4, y=0.8, z=0.2)
        self.cli("import")
        self.assertIn("UNIT_SUSPECT", self.codes())

    def test_dxf_problems(self):
        self.parts(self.laser())
        path = self.ex / "TST-L-001_panel.dxf"
        cases = {
            "DXF_DUPLICATE": lambda m: m.add_line((5, 0), (25, 0), dxfattribs={"layer": "CUT"}),
            "DXF_OPEN": lambda m: m.add_line((5, 5), (15, 5), dxfattribs={"layer": "CUT"}),
            "DXF_ANNOTATION": lambda m: m.add_text("圖框", dxfattribs={"layer": "CUT"}),
            "DXF_LAYER": lambda m: m.add_circle((5, 5), 1, dxfattribs={"layer": "misc"}),
        }
        for code, extra in cases.items():
            dxf_file(path, extra=extra)
            self.cli("import")
            self.assertIn(code, self.codes(), code)
        dxf_file(path, units=1)
        self.cli("import")
        self.assertIn("UNIT_SUSPECT", self.codes())
        dxf_file(path, width=900)
        self.cli("import")
        self.assertIn("TOO_LARGE", self.codes())

    def test_dxf_closed_shapes_pass(self):
        def extra(m):
            attrs = {"layer": "CUT"}
            m.add_circle((10, 10), 3, dxfattribs=attrs)
            m.add_line((40, 0), (50, 0), dxfattribs=attrs)
            m.add_arc((45, 0), 5, 0, 180, dxfattribs=attrs)
            m.add_line((0, 5), (10, 5), dxfattribs={"layer": "ENGRAVE"})
        self.parts(self.laser())
        dxf_file(self.ex / "TST-L-001_panel.dxf", extra=extra)
        self.cli("import")
        self.assertEqual(self.codes(), set())

    def test_banned_material_cannot_be_waived_or_trialled(self):
        self.parts(self.laser(material="PVC 板", waivers={"BANNED_MATERIAL": "試試"}))
        dxf_file(self.ex / "TST-L-001_panel.dxf")
        self.cli("import")
        self.assertIn("BANNED_MATERIAL", self.codes())
        self.cli("trial", expect=2)

    def test_material_matching_is_by_word(self):
        self.parts(self.laser(material="Spec board"))
        self.assertNotIn("CAUTION_MATERIAL", self.codes("warn"))

    def test_waiver_downgrades_and_is_recorded(self):
        self.parts(self.printed(waivers={"MESH_OPEN": "切片軟體可修復"}))
        self.export_printed(drop=1)
        self.cli("import")
        self.assertEqual(self.codes(), set())
        self.release()
        manifest = json.loads((self.root / "02_release/R01/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["waivers"][0]["code"], "MESH_OPEN")

    def test_bad_data(self):
        self.parts(self.printed(rev=False), self.laser(id="TST-P-002"))
        self.assertLessEqual({"BAD_REV", "BAD_ID"}, self.codes())
        self.parts(self.printed(origin="downloaded"))
        self.assertIn("NO_LICENSE", self.codes())

    def test_required_drawing_and_unused_file(self):
        self.parts(self.printed(drawing_required=True))
        self.export_printed()
        dxf_file(self.ex / "TST-P-001_base.dxf")
        self.cli("import")
        self.assertIn("MISSING_FILE", self.codes())
        self.assertIn("UNUSED_FILE", self.codes("warn"))
        (self.ex / "TST-P-001_base.pdf").write_bytes(b"%PDF-1.4\n/MediaBox [0 0 842 595]\n")
        self.cli("import")
        self.assertEqual(self.codes(), set())

    def test_trial_marks_draft(self):
        self.parts(self.printed())
        self.export_printed()
        self.cli("trial", "--note", "測配合")
        self.assertTrue((self.root / "03_trial/T001/TST-P-001_A_base_DRAFT.stl").is_file())

    def test_compare_bom(self):
        self.parts(self.printed())
        bom = self.tmp / "bom.csv"
        bom.write_text("料號,數量\nTST-P-001,3\n", encoding="utf-8-sig")
        self.cli("compare-bom", "--csv", str(bom), expect=2)

    def test_lite_project(self):
        lite = self.tmp / "lite"
        self.cli("init", "--code", "LT", "--lite", project=lite)
        self.assertFalse((lite / "profiles").exists())
        self.assertTrue((lite / ".gitattributes").is_file())


class AdoptTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.old = self.tmp / "old"
        (self.old / "OldVersions").mkdir(parents=True)
        (self.old / "bracket.ipt").write_bytes(b"native")
        box_stl(self.old / "bracket.stl")
        box_stl(self.old / "bracket_v2.stl", x=12)
        dxf_file(self.old / "side.dxf")
        (self.old / "OldVersions" / "bracket.0001.ipt").write_bytes(b"old")
        self.out = self.tmp / "plan"

    def snapshot(self):
        return {p.relative_to(self.old).as_posix(): p.read_bytes() for p in self.old.rglob("*") if p.is_file()}

    def test_scan_and_apply_keep_source_untouched(self):
        before = self.snapshot()
        self.cli("adopt", "scan", "--source", str(self.old), "--out", str(self.out))
        plan = self.out / "adopt_plan.csv"
        rows = read_csv(plan)
        ids = {r["part_id"] for r in rows if r["part_id"]}
        self.assertEqual(ids, {"TST-P-001", "TST-L-001"})
        self.cli("adopt", "apply", "--source", str(self.old), "--plan", str(plan))
        self.assertEqual(before, self.snapshot())
        design = self.root / "01_design"
        self.assertTrue((design / "native/legacy/bracket.ipt").is_file())
        self.assertFalse((design / "native/legacy/OldVersions").exists())
        self.assertIn("UNVERIFIED", self.codes())
        self.assertIn("native/legacy/bracket.ipt", (self.root / "parts.yaml").read_text(encoding="utf-8"))
        self.cli("adopt", "apply", "--source", str(self.old), "--plan", str(plan))

    def test_apply_rejects_paths_outside_project(self):
        plan = self.tmp / "evil.csv"
        for new_path in ("../escape.txt", "02_release/R01/x.stl"):
            plan.write_text(f"action,type,old_path,new_path\ncopy,other,bracket.ipt,{new_path}\n",
                            encoding="utf-8")
            self.cli("adopt", "apply", "--source", str(self.old), "--plan", str(plan), expect=2)


if __name__ == "__main__":
    unittest.main()
