"""產生 BOM、列印、切割、採購與重做清單（CSV 與 XLSX）。"""
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .common import read_csv, rules, write_csv


def release_name(part, kind, ext):
    return f"{part['id']}_{part['rev']}_{part['name']}{ext}"


def _bbox(selected, kind):
    size = (selected.get(kind) or {}).get("info", {}).get("size_mm")
    return " x ".join(f"{v:.1f}" for v in size) if size else ""


def made_quantities(project):
    path = project.root / "04_production" / "made.csv"
    if not path.is_file():
        return None
    made = {}
    for row in read_csv(path):
        try:
            qty = int(row.get("qty") or 0)
        except ValueError:
            continue
        key = (row.get("id", "").strip(), row.get("rev", "").strip())
        made[key] = made.get(key, 0) + qty
    return made


def rework_rows(project, entries, previous):
    """previous 是上一個未作廢版本的 料號->料件。"""
    made = made_quantities(project)
    rows = []
    for part, selected in entries:
        if part["category"] not in "PL":
            continue
        old = previous.get(part["id"])
        if not old:
            reason, need = "新增", part["qty"]
        elif old["rev"] != part["rev"]:
            reason, need = f"改版 {old['rev']}→{part['rev']}", part["qty"]
        elif part["qty"] > old["qty"]:
            reason, need = "數量增加", part["qty"] - old["qty"]
        else:
            reason, need = "", 0
        if made is not None:
            usable = [part["rev"], *(part.get("compatible_revs") or [])]
            need = max(0, part["qty"] - sum(made.get((part["id"], r), 0) for r in set(usable)))
            reason = reason or "尚未做足"
        if need:
            kind = "stl" if part["category"] == "P" else "dxf"
            ext = selected[kind]["path"].suffix.lower() if kind in selected else ""
            rows.append({**part, "need": need, "reason": reason,
                         "file": release_name(part, kind, ext) if ext else ""})
    active = {part["id"] for part, _ in entries}
    for pid, old in previous.items():
        if pid not in active and old["category"] in "PL":
            rows.append({**old, "need": 0, "reason": "作廢，請勿再製作", "file": ""})
    return rows


def build_rows(project, entries, previous):
    params = project.params()
    kerf = {"cad": "已在 CAD 補償", "laser_software": "在雷切軟體補償", "none": "不補償"}.get(
        params.get("kerf_compensation"), "")
    tables = {"BOM": [], "print": [], "cut": [], "purchase": []}
    labels = {k: v["label"] for k, v in rules()["categories"].items()}
    for seq, (part, selected) in enumerate(sorted(entries, key=lambda e: e[0]["id"]), 1):
        base = {**part, "seq": seq}
        tables["BOM"].append({**base, "category": labels[part["category"]]})
        settings = dict((project.profile(part.get("profile")) or {}).get("settings") or {})
        if part["category"] == "P":
            slicer = part.get("slicer") or {}
            tables["print"].append({
                **settings, **base, "minutes": slicer.get("minutes"), "grams": slicer.get("grams"),
                "file": release_name(part, "stl", ".stl"), "bbox": _bbox(selected, "stl")})
        elif part["category"] == "L":
            tables["cut"].append({**settings, **base, "kerf": kerf,
                                  "file": release_name(part, "dxf", ".dxf"),
                                  "bbox": _bbox(selected, "dxf")})
        elif part["category"] == "B":
            tables["purchase"].append(base)
    tables["rework"] = [{**r, "category": labels[r["category"]]}
                        for r in rework_rows(project, entries, previous)]
    return tables


def write_lists(folder, project, release, tables, approved_by):
    folder.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    book.remove(book.active)
    titles = {"BOM": "BOM", "print": "列印清單", "cut": "切割清單",
              "purchase": "採購清單", "rework": "重印重切清單"}
    for key, columns in rules()["lists"].items():
        headers = [h for _, h in columns]
        rows = [["" if r.get(k) is None else r.get(k) for k, _ in columns] for r in tables[key]]
        rows = [[v if isinstance(v, (int, float, str)) else str(v) for v in row] for row in rows]
        write_csv(folder / f"{project.code}_{release}_{key}.csv", headers, rows)
        sheet = book.create_sheet(titles[key])
        sheet.append([f"專案 {project.code}　版本 {release}　狀態 Released　核准 {approved_by}"])
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"      # 文字一律不當公式
        for cell in sheet[2]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="DDE3EA")
        sheet["A1"].font = Font(bold=True)
        for i, header in enumerate(headers, 1):
            width = max([len(str(header))] + [len(str(r[i - 1])) for r in rows])
            sheet.column_dimensions[get_column_letter(i)].width = min(48, width * 1.6 + 3)
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top")
        sheet.freeze_panes = "A3"
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.print_title_rows = "1:2"
    book.save(folder / f"{project.code}_{release}_lists.xlsx")
