import importlib.util
import json
import unittest

from helpers import ProjectCase, laser, printed

MODEL = """import cadquery as cq

def build(p):
    finger = cq.Workplane("XY").box(10, p["finger_len"], 6)
    plate = (cq.Workplane("XY").rect(80, 50).extrude(p["t"]).edges("|Z").fillet(5)
             .faces(">Z").workplane().pushPoints([(-30, 15), (30, 15)]).hole(3.2)
             .faces(">Z").workplane().slot2D(20, 4).cutThruAll())
    mark = cq.Workplane("XY").center(0, -15).rect(20, 4)
    return {"指爪": finger, "面板": {"solid": plate, "engrave": mark}}
"""
ASSEMBLY = """import cadquery as cq

def build(parts, p):
    a = cq.Assembly()
    for name, shape in parts.items():
        a.add(shape, name=name)
    return a
"""


@unittest.skipUnless(importlib.util.find_spec("cadquery"), "未安裝 CadQuery")
class CadQueryTest(ProjectCase):
    def setUp(self):
        super().setUp()
        (self.cur / "模型" / "夾爪").mkdir()
        (self.cur / "模型" / "夾爪" / "夾爪.py").write_text(MODEL, encoding="utf-8")
        (self.cur / "模型" / "整機.py").write_text(ASSEMBLY, encoding="utf-8")
        self.params(40)
        self.parts(指爪=printed(模型="夾爪/夾爪.py"), 面板=laser(模型="夾爪/夾爪.py"))

    def params(self, length, thickness=3.0):
        (self.cur / "設定" / "介面與參數.yaml").write_text(
            f"切縫補償: 雷切軟體\n參數: {{finger_len: {length}, t: {thickness}}}\n", encoding="utf-8")

    def manifest(self):
        return json.loads((self.cur / "輸出/manifest.json").read_text(encoding="utf-8"))

    def test_draw_preview_publish_revise(self):
        self.cli("preview")
        for name in ("指爪", "面板", "整機"):
            self.assertEqual((self.cur / "輸出/預覽" / f"{name}.png").read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.publish("首版")
        out = self.cur / "輸出"
        for rel in ("列印/指爪_V1.0.stl", "STEP/指爪_V1.0.step", "雷切/面板_V1.0.dxf", "整機.step"):
            self.assertTrue((out / rel).is_file(), rel)
        self.assertEqual(self.manifest()["warnings"], [])
        self.cli("new")
        self.publish("未改")           # 重新匯出相同模型不換版號
        self.assertEqual({p["版本"] for p in self.manifest()["零件"].values()}, {"V1.0"})
        self.cli("new")
        self.params(45)
        self.publish("加長指爪")
        versions = {n: p["版本"] for n, p in self.manifest()["零件"].items()}
        self.assertEqual(versions, {"指爪": "V1.2", "面板": "V1.0"})
        self.assertEqual(list(self.cur.rglob("__pycache__")), [])

    def test_thickness_mismatch_and_pocket_are_rejected(self):
        self.params(40, thickness=2.0)
        self.assertIn("NOT_FLAT", self.codes())
        self.params(40)
        path = self.cur / "模型" / "夾爪" / "夾爪.py"
        path.write_text(MODEL.replace('return {', 'plate = plate.faces(">Z").workplane().center(0, 15)'
                                      '.rect(5, 5).cutBlind(-1)\n    return {'), encoding="utf-8")
        self.assertIn("NOT_FLAT", self.codes())

    def test_model_error_is_reported(self):
        (self.cur / "模型" / "夾爪" / "夾爪.py").write_text("def build(p):\n    return 1 / 0\n", encoding="utf-8")
        self.assertIn("MODEL", self.codes())


if __name__ == "__main__":
    unittest.main()
