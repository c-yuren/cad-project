import contextlib
import io
import pathlib
import struct
import sys
import tempfile
import unittest

import ezdxf
import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))

import cad_release  # noqa: E402
from cadrel.checks import check_project  # noqa: E402
from cadrel.project import Project  # noqa: E402


def box_stl(path, x=10, y=20, z=5, drop=0):
    v = [(i, j, k) for i in (0, x) for j in (0, y) for k in (0, z)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = [t for a, b, c, d in quads for t in ((v[a], v[b], v[c]), (v[a], v[c], v[d]))]
    tris = tris[:len(tris) - drop]
    data = bytearray(80) + struct.pack("<I", len(tris))
    for tri in tris:
        data += struct.pack("<12fH", 0, 0, 0, *(c for p in tri for c in p), 0)
    path.write_bytes(bytes(data))


def step_file(path, content="A", unit="SI_UNIT(.MILLI.,.METRE.)", stamp="2026-01-01"):
    path.write_text(f"ISO-10303-21;\nHEADER;\nFILE_NAME('x','{stamp}');\nENDSEC;\nDATA;\n"
                    f"#1=({unit});\n#2=PRODUCT('{content}');\nENDSEC;\nEND-ISO-10303-21;\n",
                    encoding="ascii")


def dxf_file(path, width=30, height=20, units=4, layer="CUT", extra=None):
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = units
    pts = [(0, 0), (width, 0), (width, height), (0, height)]
    doc.modelspace().add_lwpolyline(pts, close=True, dxfattribs={"layer": layer})
    if extra:
        extra(doc.modelspace())
    doc.saveas(path)


class ProjectCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = pathlib.Path(temp.name)
        self.root = self.tmp / "proj"
        self.cli("init", "--code", "TST")
        self.ex = self.root / "01_design" / "exchange"

    def cli(self, *args, project=None, expect=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cad_release.main([*args, "--project", str(project or self.root)])
        if expect is not None:
            self.assertEqual(code, expect, out.getvalue())
        return out.getvalue()

    def parts(self, *parts):
        (self.root / "parts.yaml").write_text(
            yaml.safe_dump({"schema_version": 1, "parts": list(parts)}, allow_unicode=True), encoding="utf-8")

    def printed(self, **kw):
        return {"id": "TST-P-001", "name": "base", "category": "P", "rev": "A", "qty": 2,
                "material": "PLA", "profile": "fdm-pla", **kw}

    def laser(self, **kw):
        return {"id": "TST-L-001", "name": "panel", "category": "L", "rev": "A", "qty": 1,
                "material": "壓克力", "thickness_mm": 2.85, "profile": "laser-acrylic-3mm", **kw}

    def export_printed(self, stem="TST-P-001_base", **kw):
        box_stl(self.ex / f"{stem}.stl", **kw)
        step_file(self.ex / f"{stem}.step", content=str(sorted(kw.items())))

    def codes(self, level="error"):
        return {f.code for f in check_project(Project(self.root)).findings if f.level == level}

    def release(self, reason="首版", **kw):
        return self.cli("release", "--approved-by", "王小明", "--reason", reason,
                        "--checklist-confirmed", **kw)
