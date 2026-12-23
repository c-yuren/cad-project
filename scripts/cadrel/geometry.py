"""檔案檢查與內容指紋。指紋忽略時間戳記等表頭，用來判斷幾何是否真的改變。"""
import hashlib
import math
import re
import struct
from collections import Counter

from .common import LFS_HINT, Finding, is_lfs_pointer, rules, sha256

# ---------------------------------------------------------------- STL


def read_stl(path):
    data = path.read_bytes()
    if len(data) >= 84:
        count = struct.unpack_from("<I", data, 80)[0]
        if len(data) == 84 + 50 * count:
            tris = []
            for i in range(count):
                v = struct.unpack_from("<12f", data, 84 + 50 * i)
                tris.append((v[3:6], v[6:9], v[9:12]))
            return tris, False
    text = data.decode("ascii", errors="replace")
    if not text.lstrip().startswith("solid"):
        raise ValueError("不是有效的 STL（大小與面數不符，可能已損毀或仍是 LFS 指標檔）")
    points = [tuple(map(float, m)) for m in
              re.findall(r"vertex\s+(\S+)\s+(\S+)\s+(\S+)", text)]
    if len(points) % 3:
        raise ValueError("ASCII STL 頂點數不是 3 的倍數")
    return [tuple(points[i:i + 3]) for i in range(0, len(points), 3)], True


def check_stl(path, target):
    cfg, out, info = rules()["stl"], [], {}

    def add(level, code, msg):
        out.append(Finding(level, code, target, msg))

    try:
        tris, ascii_ = read_stl(path)
    except ValueError as exc:
        add("error", "FILE_INVALID", str(exc))
        return out, info, sha256(path)
    if not tris:
        add("error", "FILE_INVALID", "STL 沒有任何三角面")
        return out, info, sha256(path)
    if not all(math.isfinite(c) for t in tris for p in t for c in p):
        add("error", "FILE_INVALID", "STL 含非有限座標")
        return out, info, sha256(path)
    if ascii_:
        add("warn", "STL_ASCII", "規範為二進位 STL")
    keyed = [tuple(tuple(round(c, 4) + 0.0 for c in p) for p in t) for t in tris]
    edges, degenerate, canon = Counter(), 0, []
    for a, b, c in keyed:
        canon.append(min((a, b, c), (b, c, a), (c, a, b)))
        if len({a, b, c}) < 3:
            degenerate += 1
            continue
        edges.update([(a, b), (b, c), (c, a)])
    bad = sum(1 for (a, b), n in edges.items() if n != 1 or edges.get((b, a), 0) != 1)
    if bad:
        add("error", "MESH_OPEN", f"網格未封閉或法向不一致（{bad} 條異常邊）")
    if degenerate:
        add("warn", "MESH_DEGENERATE", f"{degenerate} 個退化三角面")
    pts = [p for t in keyed for p in t]
    size = [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]
    info = {"size_mm": size}
    if max(size) < cfg["min_size_mm"]:
        add("error", "UNIT_SUSPECT", f"最大邊只有 {max(size):.4f}，請確認匯出單位是 mm")
    elif max(size) < cfg["warn_size_mm"]:
        add("warn", "UNIT_SUSPECT", f"最大邊只有 {max(size):.2f} mm，請確認單位")
    fingerprint = hashlib.sha256(repr(sorted(canon)).encode()).hexdigest()
    return out, info, fingerprint


# ---------------------------------------------------------------- STEP


def check_step(path, target):
    out = []
    text = path.read_bytes().decode("latin-1")
    if not text.lstrip().startswith("ISO-10303-21"):
        out.append(Finding("error", "FILE_INVALID", target, "不是有效的 STEP 檔"))
        return out, {}, sha256(path)
    compact = re.sub(r"\s+", "", text.upper())
    if re.search(r"CONVERSION_BASED_UNIT\('(INCH|FOOT)", compact):
        out.append(Finding("error", "UNIT_SUSPECT", target, "STEP 使用英制單位，規範為 mm"))
    elif "SI_UNIT(.MILLI.,.METRE.)" not in compact:
        if "SI_UNIT($,.METRE.)" in compact:
            out.append(Finding("error", "UNIT_SUSPECT", target, "STEP 單位是公尺，規範為 mm"))
        else:
            out.append(Finding("warn", "UNIT_SUSPECT", target, "讀不到 STEP 長度單位"))
    start = text.find("DATA;")
    body = text[start:] if start >= 0 else text
    # OpenCascade 每次匯出會在產品名稱加流水號，不算內容變更
    body = re.sub(r"(Open CASCADE STEP translator [\d.]+)[ \d.]*", r"\1", body)
    fingerprint = hashlib.sha256(re.sub(r"\s+", "", body).encode("latin-1")).hexdigest()
    return out, {}, fingerprint


# ---------------------------------------------------------------- DXF


def _xy(p):
    return (round(float(p[0]), 4) + 0.0, round(float(p[1]), 4) + 0.0)


def _flatten(entities, layer=None, depth=0):
    """展開圖塊與多段線，回傳 (entity, layer)。圖塊內圖層 0 繼承插入圖層。"""
    for e in entities:
        own = e.dxf.get("layer", "0")
        eff = layer if (layer and own == "0") else own
        if e.dxftype() in ("INSERT", "LWPOLYLINE", "POLYLINE") and depth < 8:
            yield from _flatten(e.virtual_entities(), eff, depth + 1)
        else:
            yield e, eff


def _layer_role(name, cfg):
    for role, names in cfg["layers"].items():
        if name.upper() in (n.upper() for n in names):
            return role
    if name == "0" and cfg["default_layer_as_cut"]:
        return "default"
    return None


class _Nodes:
    """把容差內的端點併成同一節點。"""

    def __init__(self, tol):
        self.tol, self.grid, self.degree = tol, {}, []
        self.points = []

    def add(self, p):
        gx, gy = int(math.floor(p[0] / self.tol)), int(math.floor(p[1] / self.tol))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for i in self.grid.get((gx + dx, gy + dy), []):
                    if math.dist(p, self.points[i]) <= self.tol:
                        self.degree[i] += 1
                        return
        self.grid.setdefault((gx, gy), []).append(len(self.points))
        self.points.append(p)
        self.degree.append(1)


def _overlaps(lines, tol):
    """回傳共線且重疊的線段對數（含完全重複）。"""
    groups = []   # (方向, 原點, [區間])
    count = 0
    for a, b in sorted(lines, key=lambda s: -math.dist(*s)):
        length = math.dist(a, b)
        if length <= tol:
            continue
        for ux, uy, o, spans in groups:
            off = lambda p: abs((p[0] - o[0]) * uy - (p[1] - o[1]) * ux)
            if off(a) <= tol and off(b) <= tol:
                t = sorted((p[0] - o[0]) * ux + (p[1] - o[1]) * uy for p in (a, b))
                if any(min(t[1], s[1]) - max(t[0], s[0]) > tol for s in spans):
                    count += 1
                spans.append(tuple(t))
                break
        else:
            ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
            groups.append((ux, uy, a, [(0.0, length)]))
    return count


def check_dxf(path, target):
    import ezdxf
    from ezdxf import recover

    cfg, out, info = rules()["dxf"], [], {}
    tol = cfg["tolerance_mm"]

    def add(level, code, msg):
        out.append(Finding(level, code, target, msg))

    try:
        try:
            doc = ezdxf.readfile(path)
        except ezdxf.DXFStructureError:
            doc, _ = recover.readfile(path)
            add("warn", "DXF_RECOVERED", "DXF 結構有問題，已嘗試修復讀取")
        items = list(_flatten(doc.modelspace()))
    except Exception as exc:  # ezdxf 對損毀檔案丟出的例外種類不固定
        add("error", "FILE_INVALID", f"無法讀取 DXF：{exc}")
        return out, info, sha256(path)

    units = doc.header.get("$INSUNITS", 0)
    if units == 0:
        add("warn", "DXF_UNITLESS", "DXF 未宣告單位，請在雷切軟體以 mm 匯入並核對尺寸")
    elif units != 4:
        add("error", "UNIT_SUSPECT", f"DXF 單位代碼 {units}，規範為 mm（4）")

    nodes, lines, curves, extent, prints = _Nodes(tol), [], Counter(), [], []
    unknown, default_used, cut_count = set(), False, 0
    for e, layer in items:
        kind = e.dxftype()
        role = _layer_role(layer, cfg)
        if kind == "DIMENSION":
            add("error", "DXF_ANNOTATION", "含尺寸標註，雷切檔不可含尺寸與圖框")
            prints.append((kind, layer.upper()))
            continue
        if kind == "POINT":
            continue
        if role is None:
            unknown.add(layer)
        default_used |= role == "default"
        is_cut = role in ("cut", "default")
        try:
            if kind == "LINE":
                pts = [_xy(e.dxf.start), _xy(e.dxf.end)]
                key = (kind, tuple(sorted(pts)))
                closed = False
            elif kind == "CIRCLE":
                c, r = _xy(e.ocs().to_wcs(e.dxf.center)), round(e.dxf.radius, 4)
                pts = [(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)]
                key, closed = (kind, c, r), True
            elif kind == "ARC":
                mid = (e.dxf.start_angle + ((e.dxf.end_angle - e.dxf.start_angle) % 360) / 2)
                m = _xy(next(iter(e.vertices([mid]))))
                pts = [_xy(e.start_point), m, _xy(e.end_point)]
                key = (kind, tuple(sorted((pts[0], pts[2]))), m)
                closed = False
            elif kind in ("SPLINE", "ELLIPSE"):
                pts = [_xy(p) for p in e.flattening(tol)]
                key = (kind, tuple(min(pts, pts[::-1])))
                closed = math.dist(pts[0], pts[-1]) <= tol
            elif kind in ("TEXT", "MTEXT"):
                if is_cut:
                    add("error", "DXF_ANNOTATION", "切割圖層含文字（圖框或註記請移除）")
                else:
                    add("warn", "DXF_TEXT", "雕刻文字請先轉成外框線，避免字型缺漏")
                value = e.plain_text()
                prints.append((kind, layer.upper(), value, _xy(e.dxf.insert)))
                continue
            else:
                add("error" if is_cut else "warn", "DXF_ENTITY", f"不支援的圖元 {kind}")
                prints.append((kind, layer.upper()))
                continue
        except Exception as exc:
            add("error", "DXF_ENTITY", f"{kind} 無法解析：{exc}")
            continue
        prints.append((key, role or layer.upper()))
        if not is_cut:
            continue
        cut_count += 1
        extent.extend(pts)
        if kind == "LINE":
            lines.append(tuple(pts))
        else:
            curves[key] += 1
        if not closed:
            ends = (pts[0], pts[-1])
            if math.dist(*ends) > tol:
                nodes.add(ends[0])
                nodes.add(ends[1])

    if unknown:
        add("error", "DXF_LAYER", f"未定義的圖層：{', '.join(sorted(unknown))}（切割用 CUT，雕刻用 ENGRAVE）")
    if default_used:
        add("warn", "DXF_LAYER0", "圖層 0 視為切割，建議改用 CUT")
    if not cut_count:
        add("error", "DXF_EMPTY", "沒有任何切割圖元")
    open_ends = sum(1 for d in nodes.degree if d % 2)
    if open_ends:
        add("error", "DXF_OPEN", f"切割輪廓未封閉或有分岔（{open_ends} 個端點）")
    dup = _overlaps(lines, tol) + sum(n - 1 for n in curves.values() if n > 1)
    if dup:
        add("error", "DXF_DUPLICATE", f"{dup} 處重複或重疊的切割線，會重複燒切")
    if extent:
        info = {"size_mm": [max(p[i] for p in extent) - min(p[i] for p in extent) for i in (0, 1)]}
    fingerprint = hashlib.sha256(repr(sorted(map(repr, prints))).encode()).hexdigest()
    # 同一訊息只回報一次
    unique = {(f.level, f.code, f.message): f for f in out}
    return list(unique.values()), info, fingerprint


# ---------------------------------------------------------------- PDF


def check_drawing(path, target):
    out = []
    data = path.read_bytes()
    if not data.startswith(b"%PDF"):
        out.append(Finding("error", "FILE_INVALID", target, "不是有效的 PDF"))
        return out, {}, sha256(path)
    boxes = re.findall(rb"/MediaBox\s*\[\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)", data)
    for box in boxes:
        x0, y0, x1, y1 = map(float, box)
        size = sorted((x1 - x0, y1 - y0))
        if not any(abs(size[0] - w) < 5 and abs(size[1] - h) < 5 for w, h in ((595, 842), (842, 1191))):
            out.append(Finding("warn", "PAPER_SIZE", target, "圖紙不是 A4 或 A3"))
            break
    return out, {}, sha256(path)


def inspect(kind, path, target):
    """回傳 (findings, info, fingerprint)。"""
    if is_lfs_pointer(path):
        return [Finding("error", "FILE_INVALID", target, LFS_HINT)], {}, sha256(path)
    checker = {"stl": check_stl, "step": check_step, "dxf": check_dxf, "drawing": check_drawing}.get(kind)
    if checker:
        return checker(path, target)
    return [], {}, sha256(path)
