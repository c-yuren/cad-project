import json
import unittest

import yaml
from openpyxl import load_workbook

from helpers import ProjectCase, box_stl, dxf_file, laser, pdf_file, printed
from cadrel.common import rules


class FlowTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.parts(指爪=printed(), 面板=laser(), M3螺絲={"製程": "外購", "數量": 4, "機構": "共用"})
        box_stl(self.cur / "夾爪" / "指爪.stl")
        dxf_file(self.cur / "底座" / "面板.dxf")

    def change_finger(self, x):
        box_stl(self.cur / "夾爪" / "指爪.stl", x=x)

    def sheet(self, name, version=None):
        path = (self.root / "舊版本" / version if version else self.cur) / "輸出" / "清單.xlsx"
        rows = [[c.value for c in r] for r in load_workbook(path)[name].iter_rows()]
        return [dict(zip(rows[1], r)) for r in rows[2:]]

    def pending(self):
        return {r["零件"]: (r["版本"], r["需製作數量"]) for r in self.sheet("待製作")}

    def test_first_publish(self):
        self.publish("首版")
        out = self.cur / "輸出"
        self.assertTrue((out / "列印" / "指爪_V1.0.stl").is_file())
        self.assertTrue((out / "雷切" / "面板_V1.0.dxf").is_file())
        self.assertEqual(len(self.sheet("全部零件")), 3)
        self.assertEqual(self.sheet("列印")[0]["層高_mm"], 0.2)
        self.assertEqual(self.sheet("列印")[0]["機構"], "夾爪")
        self.assertEqual(self.pending(), {"指爪": ("V1.0", 2), "面板": ("V1.0", 1)})
        self.assertIn("新增 夾爪／指爪", (self.root / "文件/變更紀錄.md").read_text(encoding="utf-8"))
        self.publish(expect=2)          # 已出版不可再出版

    def test_new_version_keeps_old_and_labels_only_changed(self):
        self.publish("首版")
        self.cli("new")
        self.assertEqual(self.cur.name, "V1.1")
        self.assertTrue((self.root / "舊版本/V1.0/輸出/清單.xlsx").is_file())
        self.assertFalse((self.cur / "輸出/清單.xlsx").exists())
        self.change_finger(11)
        self.publish("指爪加寬")
        self.assertTrue((self.cur / "輸出/列印/指爪_V1.1.stl").is_file())
        self.assertTrue((self.cur / "輸出/雷切/面板_V1.0.dxf").is_file())
        self.cli("verify")

    def test_pending_follows_what_was_actually_made(self):
        self.publish("首版")
        self.cli("made", "--part", "指爪", "--qty", "1")
        self.assertEqual(self.pending()["指爪"], ("V1.0", 1))
        self.cli("made", "--all")
        self.assertEqual(self.pending(), {})
        self.cli("new")
        self.change_finger(11)
        self.publish("改")
        self.assertEqual(self.pending(), {"指爪": ("V1.1", 2)})
        self.assertIn("做過 V1.0", self.sheet("待製作")[0]["原因"])
        self.cli("new")                 # V1.1 沒做就出 V1.2，仍要列出
        self.publish("不改")
        self.assertEqual(self.pending(), {"指爪": ("V1.1", 2)})

    def test_compatible_keeps_old_prints_usable(self):
        self.publish("首版")
        self.cli("made", "--all")
        self.cli("new")
        self.change_finger(10.1)
        self.publish("倒角", "--compatible", "指爪")
        self.assertEqual(self.pending(), {})

    def test_rollback_restores_old_label(self):
        self.publish("首版")
        self.cli("made", "--all")
        self.cli("new")
        self.change_finger(11)
        self.publish("改壞")
        self.cli("rollback", "V1.0")
        self.assertEqual(self.cur.name, "V1.2")
        self.publish("退回")
        self.assertTrue((self.cur / "輸出/列印/指爪_V1.0.stl").is_file())
        self.assertEqual(self.pending(), {})

    def test_discard_returns_to_published(self):
        self.publish("首版")
        self.cli("new")
        self.change_finger(11)
        self.cli("discard", expect=2)
        self.cli("discard", "--yes")
        self.assertEqual(self.cur.name, "V1.0")
        self.assertEqual(len(list((self.root / "舊版本/_放棄").iterdir())), 1)
        self.cli("verify")

    def test_major_version(self):
        self.cli("new", "--major", expect=2)
        self.publish("首版")
        self.cli("new")
        self.cli("new", "--major")
        self.assertEqual(self.cur.name, "V2.0")

    def test_edit_after_publish_is_reported(self):
        self.publish("首版")
        self.change_finger(11)
        self.assertIn("出版後被改過", self.cli("status"))
        self.assertIn("夾爪/指爪.stl", self.cli("new"))

    def test_reject_and_status(self):
        self.publish("首版")
        self.cli("new")
        self.publish("試")
        self.cli("reject", "V1.1", "--reason", "卡住")
        self.assertIn("不採用：卡住", self.cli("status"))

    def test_tampered_old_file_blocks_reuse(self):
        self.publish("首版")
        self.cli("new")
        box_stl(self.root / "舊版本/V1.0/輸出/列印/指爪_V1.0.stl", x=99)
        self.cli("verify", expect=2)
        self.assertIn("FILE_INVALID", self.codes())

    def test_drawing_must_follow_part(self):
        self.parts(指爪=printed(出圖=True))
        self.assertIn("NO_DRAWING", self.codes())
        pdf_file(self.cur / "夾爪" / "指爪.pdf")
        self.publish("首版")
        self.cli("new")
        self.change_finger(11)
        self.assertIn("STALE_DRAWING", self.codes())
        pdf_file(self.cur / "夾爪" / "指爪.pdf", "b")
        self.publish("改")
        self.assertTrue((self.cur / "輸出/工程圖/指爪_V1.1.pdf").is_file())

    def test_user_file_in_output_survives_publish(self):
        (self.cur / "輸出" / "組裝說明.pdf").write_bytes(b"%PDF")
        self.publish("首版")
        self.assertTrue((self.cur / "輸出" / "組裝說明.pdf").is_file())


class TidyTest(ProjectCase):
    def make_old_layout(self):
        """把新專案改回舊結構：模組、IAM、yaml 都在版本第一層。"""
        for folder in ("模型", "設定"):
            for child in (self.cur / folder).iterdir():
                child.rename(self.cur / child.name)
            (self.cur / folder).rmdir()
        self.parts(指爪=printed())
        box_stl(self.cur / "夾爪模組" / "指爪.stl")
        (self.cur / "R18-2_four_hole.iam").write_bytes(b"assembly")

    def parts(self, **parts):
        path = self.cur / "設定" / "零件.yaml"
        if not path.parent.is_dir():
            path = self.cur / "零件.yaml"
        path.write_text(yaml.safe_dump({"零件": parts}, allow_unicode=True), encoding="utf-8")

    def top(self):
        return sorted(p.name for p in self.cur.iterdir())

    def test_tidy_published_old_layout(self):
        self.make_old_layout()
        self.publish("舊結構出版")
        self.assertIn("舊的資料夾結構", self.cli("status"))
        self.cli("tidy")
        self.assertEqual(self.top(), sorted(["模型", "設定", "輸出"]))
        self.assertEqual((self.cur / "模型/整機.iam").read_bytes(), b"assembly")
        self.assertTrue((self.cur / "模型/夾爪模組/指爪.stl").is_file())
        status = self.cli("status")
        self.assertNotIn("出版後被改過", status)
        self.assertNotIn("舊的資料夾結構", status)
        self.cli("verify")
        self.assertIn("已經是整理好的結構", self.cli("tidy"))
        self.cli("new")
        self.assertEqual(self.top(), sorted(["模型", "設定", "輸出"]))
        self.publish("整理後")
        manifest = json.loads((self.cur / "輸出/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["零件"]["指爪"]["版本"], "V1.0")
        self.assertEqual(manifest["零件"]["指爪"]["機構"], "夾爪模組")

    def test_tidy_refuses_to_guess_between_assemblies(self):
        self.make_old_layout()
        (self.cur / "other.iam").write_bytes(b"x")
        before = self.top()
        self.cli("tidy", expect=2)
        self.assertEqual(self.top(), before)
        self.cli("tidy", "--keep-name")
        self.assertTrue((self.cur / "模型/R18-2_four_hole.iam").is_file())


class CheckTest(ProjectCase):
    def test_list_headers_are_strings(self):
        for headers in rules()["lists"].values():
            self.assertTrue(all(isinstance(h, str) for h in headers))

    def test_blocks_what_would_ruin_the_part(self):
        self.parts(指爪=printed(), 面板=laser())
        box_stl(self.cur / "指爪.stl", drop=1)
        dxf_file(self.cur / "面板.dxf", extra=lambda m: m.add_line((5, 5), (9, 5), dxfattribs={"layer": "CUT"}))
        self.assertLessEqual({"MESH_OPEN", "DXF_OPEN"}, self.codes())
        self.publish(expect=2)
        self.assertFalse((self.cur / "輸出" / "manifest.json").exists())

    def test_ignore_and_banned(self):
        self.parts(指爪=printed(忽略={"MESH_OPEN": "切片可修"}),
                   面板=laser(材料="PVC", 忽略={"BANNED_MATERIAL": "試"}))
        box_stl(self.cur / "指爪.stl", drop=1)
        dxf_file(self.cur / "面板.dxf")
        self.assertEqual(self.codes(), {"BANNED_MATERIAL"})

    def test_consumables_need_no_quantity(self):
        self.parts(熱熔膠={"製程": "耗材"}, 線材={"製程": "耗材", "數量": "2 m"})
        self.assertEqual(self.codes(), set())
        self.publish("耗材")
        rows = [[c.value for c in r] for r in load_workbook(self.cur / "輸出/清單.xlsx")["外購"].iter_rows()]
        got = {r[0]: r[rows[1].index("數量")] for r in rows[2:]}
        self.assertEqual(got, {"熱熔膠": "適量", "線材": "2 m"})
        self.assertIn("沒有待製作", self.cli("status"))

    def test_bad_entries(self):
        self.parts(a=printed(數量=0), b={"製程": "鑄造", "數量": 1}, c=printed())
        self.assertLessEqual({"BAD_QTY", "BAD_PROCESS", "MISSING_FILE"}, self.codes())

    def test_duplicate_export_is_ambiguous(self):
        self.parts(指爪=printed())
        box_stl(self.cur / "a" / "指爪.stl")
        box_stl(self.cur / "b" / "指爪.stl")
        self.assertIn("AMBIGUOUS", self.codes())


if __name__ == "__main__":
    unittest.main()
