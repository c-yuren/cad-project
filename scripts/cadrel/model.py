"""CadQuery 模型：執行、匯出 STL/STEP/DXF、產生預覽圖。

模型檔需定義 build(p)，p 是 介面與參數.yaml 的「參數」，回傳 {零件名: 形狀}。
雷切件要雕刻或劃線時回傳 {零件名: {"solid": 形狀, "engrave": 線, "score": 線}}。
整機.py（選用）定義 build(parts, p)，回傳 cadquery.Assembly。
只執行 零件.yaml 指名的模型檔。
"""
import contextlib
import math
import runpy
import struct
import sys
import zlib

from .common import UserError
from .geometry import read_stl


def cadquery():
    try:
        import cadquery as cq
    except ImportError as exc:
        raise UserError("需要 CadQuery：pip install cadquery") from exc
    return cq


@contextlib.contextmanager
def _isolated(folder):
    """讓模型可 import 版本資料夾內的共用模組，結束後移除，不留 __pycache__。"""
    before, old_flag = set(sys.modules), sys.dont_write_bytecode
    sys.path.insert(0, str(folder))
    sys.dont_write_bytecode = True
    try:
        yield
    finally:
        sys.path.remove(str(folder))
        sys.dont_write_bytecode = old_flag
        for name in set(sys.modules) - before:
            file = getattr(sys.modules.get(name), "__file__", None)
            if file and str(file).startswith(str(folder)):
                del sys.modules[name]


def _call(version, path, *args):
    with _isolated(version.models):
        try:
            scope = runpy.run_path(str(path))
            if "build" not in scope:
                raise UserError(f"{path.name} 沒有定義 build()")
            return scope["build"](*args)
        except UserError:
            raise
        except Exception as exc:
            raise UserError(f"執行 {path.name} 失敗：{type(exc).__name__}: {exc}") from exc


class Models:
    """同一個模型檔只執行一次。"""

    def __init__(self, version):
        self.version, self.cache = version, {}
        self.params = version.design_params()[0]

    def part(self, model, name):
        if model not in self.cache:
            cadquery()
            result = _call(self.version, self.version.model_path(model), dict(self.params))
            if not isinstance(result, dict):
                raise UserError(f"{model} 的 build() 要回傳 {{零件名: 形狀}}")
            self.cache[model] = result
        if name not in self.cache[model]:
            raise UserError(f"{model} 的 build() 沒有回傳零件「{name}」")
        value = self.cache[model][name]
        return value if isinstance(value, dict) else {"solid": value}

    def assembly(self, parts):
        path = self.version.models / "整機.py"
        if not path.is_file():
            return None
        cadquery()
        return _call(self.version, path, parts, dict(self.params))


def as_workplane(shape):
    cq = cadquery()
    return shape if isinstance(shape, cq.Workplane) else cq.Workplane("XY").add(shape)


def solids(shape):
    out = []
    for value in as_workplane(shape).vals():
        out.extend(value.Solids())
    return out


def export_stl(shape, path):
    cadquery().exporters.export(as_workplane(shape), str(path), tolerance=0.02, angularTolerance=0.1)


def export_step(shape, path):
    cadquery().exporters.export(as_workplane(shape), str(path), exportType="STEP")


def export_dxf(value, path, thickness):
    """從平放在 XY 平面的等厚板產生 DXF。回傳錯誤訊息清單。"""
    cq = cadquery()
    from cadquery.occ_impl.exporters.dxf import DxfDocument

    bodies = solids(value["solid"])
    if not bodies:
        return ["沒有實體"]
    boxes = [b.BoundingBox() for b in bodies]
    zmin, zmax = min(b.zmin for b in boxes), max(b.zmax for b in boxes)
    if abs((zmax - zmin) - thickness) > 0.01:
        return [f"雷切件需平放在 XY 平面且厚度等於板厚：模型厚 {zmax - zmin:.2f}，板厚 {thickness}"]
    bottom = cq.Workplane("XY").add(bodies).faces("<Z")
    volume = sum(b.Volume() for b in bodies)
    flat = sum(f.Area() for f in bottom.vals()) * (zmax - zmin)
    if abs(volume - flat) > max(1.0, volume * 0.001):
        return ["不是等厚平板（有沉孔、斜面或凸台），雷切做不出來"]
    doc = DxfDocument()
    doc.add_layer("CUT", color=1)
    doc.add_shape(bottom, "CUT")
    for key, layer, color in (("engrave", "ENGRAVE", 5), ("score", "SCORE", 3)):
        if value.get(key) is not None:
            doc.add_layer(layer, color=color)
            doc.add_shape(as_workplane(value[key]), layer)
    doc.document.saveas(path)
    return []


# ---------------------------------------------------------------- 預覽


def _png(path, width, height, pixels):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    raw = b"".join(b"\x00" + bytes(pixels[y * width * 3:(y + 1) * width * 3]) for y in range(height))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def preview_png(stl_path, out_path, size=900):
    """由 STL 產生等角視圖 PNG（深度緩衝，僅供確認外形）。回傳外框尺寸。"""
    tris, _ = read_stl(stl_path)
    c, s = math.cos(math.radians(45)), math.sin(math.radians(45))
    tilt = math.radians(35.264)
    ct, st = math.cos(tilt), math.sin(tilt)

    def project(p):          # (畫面右, 畫面上, 深度)
        x, y = p[0] * c - p[1] * s, p[0] * s + p[1] * c
        return x, p[2] * ct + y * st, y * ct - p[2] * st

    view = [[project(p) for p in tri] for tri in tris]
    xs = [p[0] for t in view for p in t]
    ys = [p[1] for t in view for p in t]
    margin = 20
    scale = (size - 2 * margin) / (max(max(xs) - min(xs), max(ys) - min(ys)) or 1)
    width = int((max(xs) - min(xs)) * scale) + 2 * margin
    height = int((max(ys) - min(ys)) * scale) + 2 * margin
    depth = [math.inf] * (width * height)
    normal = [None] * (width * height)
    for tri in view:
        (ax, ay, az), (bx, by, bz), (dx, dy, dz) = (
            (margin + (p[0] - min(xs)) * scale, margin + (max(ys) - p[1]) * scale, p[2] * scale) for p in tri)
        area = (bx - ax) * (dy - ay) - (by - ay) * (dx - ax)
        if abs(area) < 1e-9:
            continue
        u, v = (bx - ax, by - ay, bz - az), (dx - ax, dy - ay, dz - az)
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        length = math.hypot(*n) or 1.0
        n = tuple(k / length for k in n)
        if n[2] > 0:          # 統一朝向觀察者
            n = tuple(-k for k in n)
        for y in range(max(0, int(min(ay, by, dy))), min(height, int(max(ay, by, dy)) + 2)):
            for x in range(max(0, int(min(ax, bx, dx))), min(width, int(max(ax, bx, dx)) + 2)):
                px, py = x + 0.5, y + 0.5
                w1 = ((px - ax) * (dy - ay) - (py - ay) * (dx - ax)) / area
                w2 = ((bx - ax) * (py - ay) - (by - ay) * (px - ax)) / area
                if w1 < -1e-6 or w2 < -1e-6 or w1 + w2 > 1 + 1e-6:
                    continue
                z = az + w1 * (bz - az) + w2 * (dz - az)
                i = y * width + x
                if z < depth[i]:
                    depth[i], normal[i] = z, n
    pixels = bytearray([255]) * (width * height * 3)
    for y in range(height):
        for x in range(width):
            i = y * width + x
            n = normal[i]
            edge = False
            for j in ((i + 1) if x + 1 < width else i, (i + width) if y + 1 < height else i):
                m = normal[j]
                if (n is None) != (m is None) or (n and m and (
                        sum(a * b for a, b in zip(n, m)) < 0.9 or abs(depth[i] - depth[j]) > 4)):
                    edge = True
            if edge:
                pixels[i * 3:i * 3 + 3] = bytes((45, 55, 70))
            elif n:
                light = max(0.0, n[0] * -0.3 + n[1] * -0.75 + n[2] * -0.55)  # 左上前方打光
                g = int(100 + 135 * min(1.0, light))
                pixels[i * 3:i * 3 + 3] = bytes((g - 20, g, min(g + 20, 255)))
    _png(out_path, width, height, pixels)
    return [max(p[i] for t in tris for p in t) - min(p[i] for t in tris for p in t) for i in range(3)]
