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
from cadrel.project import Project  # noqa: E402
from cadrel.publish import check  # noqa: E402


def box_stl(path, x=10, y=20, z=5, drop=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    v = [(i, j, k) for i in (0, x) for j in (0, y) for k in (0, z)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = [t for a, b, c, d in quads for t in ((v[a], v[b], v[c]), (v[a], v[c], v[d]))]
    tris = tris[:len(tris) - drop]
    data = bytearray(80) + struct.pack("<I", len(tris))
    for tri in tris:
        data += struct.pack("<12fH", 0, 0, 0, *(c for p in tri for c in p), 0)
    path.write_bytes(bytes(data))


def dxf_file(path, width=30, height=20, units=4, layer="CUT", extra=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = units
    doc.modelspace().add_lwpolyline([(0, 0), (width, 0), (width, height), (0, height)],
                                    close=True, dxfattribs={"layer": layer})
    if extra:
        extra(doc.modelspace())
    doc.saveas(path)


def pdf_file(path, note="a"):
    path.write_bytes(f"%PDF-1.4\n%{note}\n/MediaBox [0 0 842 595]\n".encode())


class ProjectCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = pathlib.Path(temp.name)
        self.root = self.tmp / "proj"
        self.cli("init", "--name", "測試")

    def cli(self, *args, expect=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cad_release.main([*args, "--project", str(self.root)])
        self.assertEqual(code, expect, out.getvalue())
        return out.getvalue()

    @property
    def cur(self):
        return Project(self.root).current().path

    def parts(self, **parts):
        (self.cur / "設定" / "零件.yaml").write_text(
            yaml.safe_dump({"零件": parts}, allow_unicode=True), encoding="utf-8")

    def codes(self, level="error"):
        return {f.code for f in check(Project(self.root)) if f.level == level}

    def publish(self, reason="原因", *extra, expect=0):
        return self.cli("publish", "--reason", reason, *extra, expect=expect)


def printed(**kw):
    return {"製程": "列印", "數量": 2, "材料": "PLA", **kw}


def laser(**kw):
    return {"製程": "雷切", "數量": 1, "材料": "壓克力", "板厚": 3.0, **kw}
