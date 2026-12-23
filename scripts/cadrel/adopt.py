"""整理舊專案：掃描 -> 使用者修改計畫 -> 複製。原資料夾永遠只讀。"""
import pathlib
import re
import shutil

from .common import UserError, inside, kind_of, load_yaml, read_csv, rules, save_yaml, sha256, write_csv

COLUMNS = ["action", "type", "old_path", "new_path", "part_id", "name", "note"]
NATIVE = {".ipt", ".iam", ".idw", ".dwg", ".ipj", ".sldprt", ".sldasm", ".slddrw", ".f3d", ".f3z",
          ".fcstd", ".scad", ".py", ".3dm", ".blend", ".skp", ".prt", ".asm", ".catpart", ".catproduct"}
ASSEMBLY = {".iam", ".sldasm", ".asm", ".catproduct"}
JUNK_DIRS = {"oldversions", "__pycache__", ".git"}
JUNK_EXT = {".tmp", ".bak", ".fcbak", ".lck", ".dwl", ".dwl2", ".pyc"}
JUNK_NAMES = {"thumbs.db", ".ds_store", "desktop.ini"}
VENDOR_HINT = re.compile(r"(?i)vendor|purchased|toolbox|content ?cent|standard|library|外購|標準件")
STRIP = re.compile(r"(?i)([ _\-.]+(v\d+(\.\d+)*|ver\d+|rev[ _]?[a-z0-9]{1,2}|final|old|new|copy|backup)"
                   r"|[ _\-]*(最終版?|舊版|新版|複製|副本)|\s*\(\d+\))+$")


def _stem_key(path):
    return STRIP.sub("", path.stem).strip(" _-.") or path.stem


def _clean(name):
    bad = rules()["naming"]["forbidden_chars"]
    return "".join("_" if c in bad else c for c in name).strip("_") or "part"


def scan(source, out_dir, project):
    source = pathlib.Path(source).resolve()
    out_dir = pathlib.Path(out_dir).resolve()
    if not source.is_dir():
        raise UserError(f"找不到資料夾 {source}")
    if out_dir == source or inside(source, out_dir) or inside(source, project.root):
        raise UserError("計畫輸出與新專案都不可放在舊資料夾裡面")
    files = [p for p in sorted(source.rglob("*")) if p.is_file() and not p.is_symlink()]
    rows, keep, seen = [], [], {}
    for path in files:
        rel = path.relative_to(source)
        junk = (any(d.lower() in JUNK_DIRS for d in rel.parts[:-1]) or path.suffix.lower() in JUNK_EXT
                or path.name.lower() in JUNK_NAMES or path.name.startswith("~$"))
        if junk:
            rows.append({"action": "skip", "type": "junk", "old_path": rel.as_posix(), "note": "暫存或備份檔"})
            continue
        keep.append(path)
        note = []
        digest = sha256(path)
        if digest in seen:
            note.append(f"內容同 {seen[digest]}")
        seen.setdefault(digest, rel.as_posix())
        if re.search(rules()["naming"]["version_words"], path.stem):
            note.append("檔名含版本字樣")
        rows.append({"action": "copy", "type": "native" if path.suffix.lower() in NATIVE else
                     "export" if kind_of(path) else "other",
                     "old_path": rel.as_posix(), "new_path": f"01_design/native/legacy/{rel.as_posix()}",
                     "note": "；".join(note)})

    natives = {}
    for path in keep:
        if path.suffix.lower() in NATIVE:
            natives.setdefault(_stem_key(path).lower(), []).append(path)
    groups = {}
    for path in keep:
        if kind_of(path) in ("stl", "step", "dxf", "svg", "3mf"):
            groups.setdefault(_stem_key(path).lower(), []).append(path)

    next_no = {}
    for part in project.parts():
        match = re.fullmatch(rf"{project.code}-([APL])-(\d{{3}})(-\d+)?", str(part.get("id")))
        if match:
            next_no[match[1]] = max(next_no.get(match[1], 0), int(match[2]))
    for key, members in sorted(groups.items()):
        rels = [m.relative_to(source) for m in members]
        if all(any(VENDOR_HINT.search(d) for d in r.parts[:-1]) for r in rels):
            for row in rows:
                if row["old_path"] in {r.as_posix() for r in rels}:
                    row["note"] = "；".join(filter(None, [row.get("note"), "可能是外購件，未配料號"]))
            continue
        kinds = {kind_of(m) for m in members}
        sources = natives.get(key, [])
        if any(s.suffix.lower() in ASSEMBLY for s in sources):
            category, why = "A", "有同名組立檔"
        elif kinds & {"dxf", "svg"}:
            category, why = "L", "有 DXF/SVG"
        elif kinds & {"stl", "3mf"}:
            category, why = "P", "有 STL/3MF"
        else:
            category, why = "P", "只有 STEP，類別請確認"
        next_no[category] = next_no.get(category, 0) + 1
        pid = f"{project.code}-{category}-{next_no[category]:03d}"
        name = _clean(_stem_key(members[0]))
        for kind in sorted(kinds):
            same = sorted((m for m in members if kind_of(m) == kind), key=lambda m: m.stat().st_mtime)
            newest = same[-1]
            note = [why]
            if len(same) > 1:
                note.append(f"共 {len(same)} 個版本，取修改時間最新者，請確認")
            if not sources:
                note.append("找不到原始檔")
            rows.append({"action": "copy", "type": "exchange", "old_path": newest.relative_to(source).as_posix(),
                         "new_path": f"01_design/exchange/{pid}_{name}{newest.suffix.lower()}",
                         "part_id": pid, "name": name, "note": "；".join(note)})

    out_dir.mkdir(parents=True, exist_ok=True)
    plan = out_dir / "adopt_plan.csv"
    if plan.exists():
        raise UserError(f"{plan} 已存在，請換一個輸出資料夾")
    write_csv(plan, COLUMNS, [[r.get(c, "") for c in COLUMNS] for r in rows])
    return plan, rows


def apply(source, plan, project):
    source = pathlib.Path(source).resolve()
    rows = [r for r in read_csv(plan) if r.get("action", "").strip().lower() == "copy"]
    jobs, targets = [], set()
    for row in rows:
        old, new = source / row["old_path"], project.root / row["new_path"]
        if not inside(source, old) or not old.is_file():
            raise UserError(f"來源不存在或超出舊資料夾：{row['old_path']}")
        if not inside(project.design, new):
            raise UserError(f"目的地必須在 01_design/ 之內：{row['new_path']}")
        key = str(new.resolve()).lower()
        if key in targets:
            raise UserError(f"兩列使用相同目的地：{row['new_path']}")
        targets.add(key)
        if new.exists() and sha256(new) != sha256(old):
            raise UserError(f"目的地已有不同內容，不覆蓋：{row['new_path']}")
        jobs.append((row, old, new))
    copied = 0
    for _, old, new in jobs:
        if not new.exists():
            new.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old, new)
            if sha256(new) != sha256(old):
                raise UserError(f"複製後雜湊不符：{new}")
            copied += 1

    parts_path = project.root / "parts.yaml"
    data = load_yaml(parts_path)
    parts = data.get("parts") or []
    known = {str(p.get("id")) for p in parts}
    natives = {}
    for row, _, _ in jobs:
        if row.get("type") == "native":
            path = pathlib.PurePosixPath(row["new_path"])
            natives.setdefault(_stem_key(path).lower(), path.relative_to("01_design").as_posix())
    added = []
    for row, old, _ in jobs:
        pid = row.get("part_id", "").strip()
        if row.get("type") != "exchange" or not pid or pid in known:
            continue
        match = re.fullmatch(rf"{project.code}-([APL])-\d{{3}}(-\d+)?", pid)
        if not match:
            raise UserError(f"料號格式不符：{pid}")
        entry = {"id": pid, "name": row.get("name") or "part", "category": match[1], "rev": "A",
                 "qty": 1, "material": "", "verified": False}
        source_file = natives.get(_stem_key(old).lower())
        if source_file:
            entry["source"] = source_file
        parts.append(entry)
        known.add(pid)
        added.append(pid)
    header = "".join(l for l in parts_path.read_text(encoding="utf-8").splitlines(True) if l.startswith("#"))
    data["parts"] = parts
    save_yaml(parts_path, data, header)
    return copied, added
