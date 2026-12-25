"""出版：由模型或匯出檔產生完整輸出與清單，並記錄已製作數量。"""
import json
import pathlib
import re
import shutil
import tempfile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import model
from .common import Finding, UserError, is_lfs_pointer, now, read_csv, rules, save_yaml, sha256, write_csv
from .geometry import inspect
from .project import MODELS, PUBLISHED, version_key

NEVER_IGNORE = {"BANNED_MATERIAL", "BAD_NAME", "BAD_PROCESS", "BAD_QTY", "FILE_INVALID", "MODEL"}
GENERATED = ["列印", "雷切", "STEP", "工程圖", "預覽", "清單.xlsx", "整機.step", "manifest.json"]
MADE_COLUMNS = ["零件", "版本", "數量", "日期", "備註"]


def material_findings(material, target):
    out, text = [], str(material or "").lower()
    tokens = set(re.findall(r"[a-z]+", text))
    for level, group in (("error", "banned"), ("warn", "caution")):
        for rule in rules()["materials"][group]:
            if any((w in tokens) if w.isascii() else (w in text) for w in rule["match"]):
                code = "BANNED_MATERIAL" if level == "error" else "CAUTION_MATERIAL"
                prefix = "禁止雷切" if level == "error" else "雷切注意"
                out.append(Finding(level, code, target, f"{prefix} {material}：{rule['reason']}"))
    return out


def history(project, exclude=None):
    """由新到舊的已出版 manifest：[(Version, manifest)]。"""
    return [(v, v.manifest) for v in reversed(project.published()) if v.name != exclude]


class Build:
    """一次出版（或檢查）的結果，檔案先產生在暫存資料夾。"""

    def __init__(self, project, version, temp, compatible=()):
        self.project, self.version, self.temp = project, version, pathlib.Path(temp)
        self.findings, self.parts = [], {}
        past = history(project, exclude=version.name)
        self.past = past
        self.previous = past[0][1]["零件"] if past else {}
        specs = version.parts()
        if not specs:
            self.add("error", "EMPTY", "零件.yaml", "還沒有任何零件")
        unknown = set(compatible) - specs.keys()
        if unknown:
            raise UserError("--compatible 指定了不存在的零件：" + ", ".join(sorted(unknown)))
        lower = [n.lower() for n in specs]
        models = model.Models(version)
        self.shapes = {}
        for name, spec in specs.items():
            if lower.count(name.lower()) > 1:
                self.add("error", "BAD_NAME", name, "只差大小寫的同名零件")
            self._part(name, spec, models, name in compatible)
        self._assembly(models)
        self._apply_ignores(specs)

    def add(self, level, code, target, message):
        self.findings.append(Finding(level, code, target, message))

    @property
    def errors(self):
        return [f for f in self.findings if f.level == "error"]

    def _apply_ignores(self, specs):
        out = []
        for f in self.findings:
            reason = (specs.get(f.target.split("/")[0], {}).get("忽略") or {}).get(f.code)
            if f.level == "error" and reason and f.code not in NEVER_IGNORE:
                f = Finding("warn", f.code, f.target, f"{f.message}（已忽略：{reason}）")
            out.append(f)
        self.findings = out

    def _part(self, name, spec, models, compatible):
        processes = rules()["processes"]
        if not name or name.startswith(".") or any(c in rules()["forbidden_chars"] for c in name):
            return self.add("error", "BAD_NAME", name, "名稱不可含空格或 " + rules()["forbidden_chars"].strip())
        process = spec.get("製程")
        if process not in processes:
            return self.add("error", "BAD_PROCESS", name, "製程需為 " + "、".join(processes))
        qty = spec.get("數量")
        if process == "耗材":
            qty = "適量" if qty in (None, "") else qty     # 用量不精算，不擋出版
        elif type(qty) is not int or qty < 1:
            return self.add("error", "BAD_QTY", name, "數量需為正整數")
        material, thickness = spec.get("材料"), spec.get("板厚")
        if processes[process] and not material:
            self.add("error", "NO_MATERIAL", name, "缺少材料")
        if process == "雷切":
            self.findings.extend(material_findings(material, name))
            if not isinstance(thickness, (int, float)) or thickness <= 0:
                return self.add("error", "NO_THICKNESS", name, "雷切件需填實測板厚（板厚）")
        if spec.get("來源網址") and not spec.get("授權"):
            self.add("warn", "NO_LICENSE", name, "下載的模型請記錄授權")

        mechanism = spec.get("機構")
        files = self.version.find_files(name)
        for kind, found in list(files.items()):
            if len(found) > 1:
                self.add("error", "AMBIGUOUS", f"{name}/{kind}", "同名檔案超過一個：" +
                         ", ".join(p.relative_to(self.version.path).as_posix() for p in found))
            files[kind] = found[0]
        anchor = spec.get("模型") or next((p.relative_to(self.version.path).as_posix()
                                          for p in files.values()), "")
        if not mechanism:
            parts = pathlib.PurePosixPath(anchor).parts
            if parts and parts[0] == MODELS:
                parts = parts[1:]
            mechanism = parts[0] if len(parts) > 1 else ""
        record = {"製程": process, "機構": mechanism, "數量": qty, "材料": material, "板厚": thickness,
                  "版本": self.version.name, "可沿用": [], "檔案": {}, "圖面版本": None,
                  "尺寸": None, "指紋": None, "規格": spec}
        self.parts[name] = record
        if not processes[process]:          # 外購、耗材沒有檔案
            record["版本"] = ""
            return

        generated = {}
        if spec.get("模型"):
            try:
                generated = self._export(name, spec, process, models)
            except UserError as exc:
                return self.add("error", "MODEL", name, str(exc))
        sources = {k: v for k, v in files.items() if k != "drawing"}
        sources.update(generated)
        required = processes[process]
        for kind in required:
            if kind not in sources and not spec.get("模型"):
                self.add("error", "MISSING_FILE", f"{name}/{kind}", f"沒有 {kind} 檔（模型或 {name}.{kind}）")
        use = ([required[0]] + ([] if required[0] == "step" else ["step"]))
        checked = {}
        for kind in use:
            if kind not in sources:
                continue
            findings, info, fingerprint = inspect(kind, sources[kind], f"{name}/{kind}")
            self.findings.extend(findings)
            checked[kind] = (sources[kind], fingerprint)
            if kind == required[0]:
                self._size(name, kind, info.get("size_mm"), record)
        if required[0] not in checked:
            return
        record["指紋"] = [process, str(material), str(thickness), checked[required[0]][1]]
        match = next(((v, m["零件"][name]) for v, m in self.past
                      if m["零件"].get(name, {}).get("指紋") == record["指紋"]), None)
        if match:          # 內容和某個出版過的版本相同：沿用它的版本號與檔案
            old_version, old = match
            record["版本"], record["可沿用"] = old["版本"], old["可沿用"]
            checked = {}
            for kind, rel in old["檔案"].items():
                if kind == "drawing":
                    continue
                path = old_version.output / rel
                if not path.is_file() or sha256(path) != old_version.manifest["files"][rel]:
                    self.add("error", "FILE_INVALID", f"{name}/{kind}",
                             f"{old_version.name} 的 {rel} 被改動或遺失（或只有 LFS 指標）")
                else:
                    checked[kind] = (path, None)
        elif compatible and name in self.previous:
            old = self.previous[name]
            record["可沿用"] = sorted({old["版本"], *old["可沿用"]}, key=version_key)

        for kind, (source, _) in checked.items():
            self._put(record, name, kind, source, record["版本"])
        self._drawing(name, spec, files.get("drawing"), record)

    def _export(self, name, spec, process, models):
        value = models.part(spec["模型"], name)
        solid_list = model.solids(value["solid"])
        if not solid_list:
            raise UserError("模型沒有實體")
        self.shapes[name] = value["solid"]
        folder = self.temp / "raw"
        folder.mkdir(exist_ok=True)
        out = {}
        if process == "列印":
            if len(solid_list) > 1:
                self.add("warn", "MULTI_BODY", name, f"含 {len(solid_list)} 個分離實體")
            out["stl"] = folder / f"{name}.stl"
            model.export_stl(value["solid"], out["stl"])
        if process == "雷切":
            path = folder / f"{name}.dxf"
            problems = model.export_dxf(value, path, float(spec["板厚"]))
            for problem in problems:
                self.add("error", "NOT_FLAT", f"{name}/dxf", problem)
            if not problems:
                out["dxf"] = path
        out["step"] = folder / f"{name}.step"
        model.export_step(value["solid"], out["step"])
        return out

    def _size(self, name, kind, size, record):
        if not size:
            return
        record["尺寸"] = [round(v, 2) for v in size]
        key = {"stl": "列印範圍_mm", "dxf": "雷切範圍_mm"}.get(kind)
        limit = self.project.config.get(key) if key else None
        if limit and not all(s <= l + 1e-6 for s, l in zip(sorted(size), sorted(limit))):
            self.add("error", "TOO_LARGE", f"{name}/{kind}",
                     f"外框 {_fmt(size)} 超過範圍 {_fmt(limit)}")

    def _drawing(self, name, spec, source, record):
        if source is None:
            if spec.get("出圖"):
                self.add("error", "NO_DRAWING", name, f"標了出圖，但沒有 {name}.pdf")
            return
        findings, _, digest = inspect("drawing", source, f"{name}/drawing")
        self.findings.extend(findings)

        def drawing_hash(manifest):
            rel = manifest["零件"].get(name, {}).get("檔案", {}).get("drawing")
            return manifest["files"].get(rel) if rel else None

        # 圖面版號 = 這張圖第一次以此內容出版的版本
        label = next((m["零件"][name]["圖面版本"] for _, m in self.past if drawing_hash(m) == digest),
                     self.version.name)
        old = self.previous.get(name)
        if old and old["指紋"] != record["指紋"] and drawing_hash(self.past[0][1]) == digest:
            self.add("error", "STALE_DRAWING", name, "零件改了，但圖面沒有更新")
        record["圖面版本"] = label
        self._put(record, name, "drawing", source, label)

    def _put(self, record, name, kind, source, label):
        folder = rules()["kinds"][kind]["folder"]
        rel = f"{folder}/{name}_{label}{source.suffix.lower()}"
        dest = self.temp / "out" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if is_lfs_pointer(source):
            return self.add("error", "FILE_INVALID", f"{name}/{kind}", "舊檔只有 Git LFS 指標，請執行 git lfs pull")
        shutil.copyfile(source, dest)
        record["檔案"][kind] = rel

    def _assembly(self, models):
        if not (self.version.models / "整機.py").is_file():
            return
        try:
            shapes = dict(self.shapes)
            assembly = models.assembly(shapes)
            dest = self.temp / "out" / "整機.step"
            dest.parent.mkdir(parents=True, exist_ok=True)
            assembly.export(str(dest))
        except UserError as exc:
            self.add("error", "MODEL", "整機.py", str(exc))
        except Exception as exc:
            self.add("error", "MODEL", "整機.py", f"匯出組合失敗：{exc}")


def _fmt(size):
    return " x ".join(f"{v:.1f}" for v in size)


# ---------------------------------------------------------------- 清單


def made_path(project):
    return project.docs / "製作紀錄.csv"


def made_totals(project):
    path = made_path(project)
    totals = {}
    for row in (read_csv(path) if path.is_file() else []):
        try:
            key = (row.get("零件", "").strip(), row.get("版本", "").strip())
            totals[key] = totals.get(key, 0) + int(row.get("數量") or 0)
        except ValueError as exc:
            raise UserError(f"{path} 的數量不是整數：{row}") from exc
    return totals


def pending(project, parts):
    totals, rows = made_totals(project), []
    for name, part in parts.items():
        if not rules()["processes"][part["製程"]]:
            continue
        usable = {part["版本"], *part["可沿用"]}
        need = part["數量"] - sum(totals.get((name, v), 0) for v in usable)
        if need <= 0:
            continue
        older = sorted((v for n, v in totals if n == name and v not in usable), key=version_key)
        if any(totals.get((name, v)) for v in usable):
            reason = "數量不足"
        elif older:
            reason = f"已改版（做過 {', '.join(older)}）"
        else:
            reason = "尚未製作"
        main = rules()["processes"][part["製程"]][0]
        rows.append({"零件": name, "機構": part["機構"], "版本": part["版本"], "製程": part["製程"],
                     "需製作數量": need, "原因": reason,
                     "檔名": pathlib.PurePosixPath(part["檔案"].get(main, "")).name})
    return rows


def rows_for(project, parts, kerf):
    tables = {key: [] for key in rules()["lists"]}
    for name, part in sorted(parts.items(), key=lambda item: (item[1]["機構"], item[0])):
        spec = part["規格"]
        material = str(part["材料"] or "")
        defaults = (project.config.get("列印預設") or {}) if part["製程"] == "列印" else \
            (project.config.get("雷切參數") or {}).get(material, {}) if part["製程"] == "雷切" else {}
        main = next(iter(rules()["processes"][part["製程"]]), None)
        row = {**(defaults or {}), **spec, "數量": part["數量"], "零件": name, "機構": part["機構"], "版本": part["版本"],
               "檔名": pathlib.PurePosixPath(part["檔案"].get(main, "")).name,
               "板厚_mm": part["板厚"], "切縫補償": kerf,
               "外框尺寸_mm": _fmt(part["尺寸"]) if part["尺寸"] else "",
               "圖面": pathlib.PurePosixPath(part["檔案"].get("drawing", "")).name}
        tables["全部零件"].append(row)
        tables["外購" if part["製程"] == "耗材" else part["製程"]].append(row)
    tables["待製作"] = pending(project, parts)
    return tables


def _fill(sheet, title, headers, rows):
    sheet.append([title])
    sheet.append(headers)
    for row in rows:
        values = [row.get(h) for h in headers]
        sheet.append([v if isinstance(v, (int, float)) or v is None else str(v) for v in values])
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"          # 文字一律不當公式
    sheet["A1"].font = Font(bold=True)
    for cell in sheet[2]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDE3EA")
    for i, header in enumerate(headers, 1):
        width = max([len(header)] + [len(str(r.get(header) or "")) for r in rows])
        sheet.column_dimensions[get_column_letter(i)].width = min(48, width * 1.6 + 3)
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top")
    sheet.freeze_panes = "B3"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.print_title_rows = "1:2"


def write_lists(path, project, version, tables):
    book = Workbook()
    book.remove(book.active)
    name = project.config.get("名稱") or project.root.name
    for key, headers in rules()["lists"].items():
        _fill(book.create_sheet(key), f"{name}　{version}　{key}", headers, tables[key])
    book.save(path)


def refresh_pending(project):
    """製作紀錄變動後，更新最新出版版本的 待製作 工作表。"""
    published = project.published()
    if not published:
        return []
    latest = published[-1]
    rows = pending(project, latest.manifest["零件"])
    path = latest.output / "清單.xlsx"
    if path.is_file():
        book = load_workbook(path)
        index = book.sheetnames.index("待製作")
        book.remove(book["待製作"])
        _fill(book.create_sheet("待製作", index), f"{project.config.get('名稱')}　{latest.name}　待製作",
              rules()["lists"]["待製作"], rows)
        try:
            book.save(path)
        except PermissionError as exc:
            raise UserError(f"請先關閉 {path}") from exc
    return rows


# ---------------------------------------------------------------- 出版


def _changelog(project, text):
    path = project.docs / "變更紀錄.md"
    path.parent.mkdir(exist_ok=True)
    old = path.read_text(encoding="utf-8") if path.is_file() else "# 變更紀錄\n"
    head, sep, tail = old.partition("\n## ")
    body = head.rstrip("\n") + "\n\n" + text.rstrip("\n") + "\n"
    if sep:
        body += "\n## " + tail
    path.write_bytes(body.encode("utf-8"))


def changes(parts, previous):
    lines = []
    for name, part in parts.items():
        where = f"{part['機構']}／" if part["機構"] else ""
        old = previous.get(name)
        if not old:
            lines.append(f"新增 {where}{name}")
            continue
        if part["版本"] != old["版本"]:
            keep = "（舊件沿用）" if old["版本"] in part["可沿用"] else ""
            lines.append(f"修改 {where}{name}：{old['版本']} → {part['版本']}{keep}")
        elif part["圖面版本"] != old["圖面版本"]:
            lines.append(f"更新圖面 {where}{name}")
        if part["數量"] != old["數量"]:
            lines.append(f"數量 {where}{name}：{old['數量']} → {part['數量']}")
    lines += [f"移除 {name}" for name in previous.keys() - parts.keys()]
    return lines


def check(project, compatible=()):
    version = project.current()
    with tempfile.TemporaryDirectory() as temp:
        return Build(project, version, temp, compatible).findings


def publish(project, reason, compatible=()):
    version = project.current()
    if version.state == PUBLISHED:
        raise UserError(f"{version.name} 已出版。要修改請先執行 new")
    if not reason.strip():
        raise UserError("需要一句出版原因")
    with tempfile.TemporaryDirectory() as temp:
        build = Build(project, version, temp, compatible)
        if build.errors:
            raise UserError("出版前要先解決：\n" + "\n".join(str(f) for f in build.errors))
        out = pathlib.Path(temp) / "out"
        out.mkdir(exist_ok=True)
        kerf = version.design_params()[1]
        write_lists(out / "清單.xlsx", project, version.name, rows_for(project, build.parts, kerf))
        manifest = {
            "版本": version.name, "出版日期": now(), "原因": reason,
            "零件": {n: {k: v for k, v in p.items()} for n, p in build.parts.items()},
            "files": {p.relative_to(out).as_posix(): sha256(p) for p in sorted(out.rglob("*"))
                      if p.is_file() and p.name != "清單.xlsx"},
            "sources": version.source_files(),
            "warnings": [str(f) for f in build.findings if f.level == "warn"],
        }
        (out / "manifest.json").write_bytes(
            (json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n").encode("utf-8"))
        version.output.mkdir(exist_ok=True)
        try:
            clear_output(version.output)
            shutil.copytree(out, version.output, dirs_exist_ok=True)
        except PermissionError as exc:
            raise UserError(f"無法寫入輸出資料夾，請先關閉開啟中的檔案：{exc.filename}") from exc
    lines = changes(build.parts, build.previous)
    save_yaml(version.setting("版本.yaml"),
              {**version.info, "版本": version.name, "狀態": PUBLISHED, "出版日期": now(), "原因": reason})
    _changelog(project, "\n".join(
        [f"## {version.name} — {now()[:10]}", "", f"- 原因：{reason}"] +
        [f"- {line}" for line in lines or ["內容與上一版相同"]]))
    return build, lines, pending(project, build.parts)


def clear_output(folder):
    """只刪腳本產生的項目，使用者放的檔案（例如組裝說明）保留。"""
    for name in GENERATED:
        path = folder / name
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()


def record_made(project, name=None, qty=None, label=None, note="", everything=False):
    published = project.published()
    if not published:
        raise UserError("還沒有出版過任何版本")
    parts = published[-1].manifest["零件"]
    rows = read_csv(made_path(project)) if made_path(project).is_file() else []
    today = now()[:10]
    if everything:
        new = [{"零件": r["零件"], "版本": r["版本"], "數量": r["需製作數量"]} for r in pending(project, parts)]
    else:
        if name not in parts or not rules()["processes"][parts[name]["製程"]]:
            raise UserError(f"最新出版版本沒有可製作的零件「{name}」")
        if label:
            version_key(label)
        if qty is None:
            qty = next((r["需製作數量"] for r in pending(project, parts) if r["零件"] == name), 0)
        if type(qty) is not int or qty == 0:
            raise UserError("沒有待製作的數量；要記錄請指定 --qty")
        new = [{"零件": name, "版本": label or parts[name]["版本"], "數量": qty}]
    rows += [{**r, "日期": today, "備註": note} for r in new]
    project.docs.mkdir(exist_ok=True)
    write_csv(made_path(project), MADE_COLUMNS, [[r.get(c, "") for c in MADE_COLUMNS] for r in rows])
    return new, refresh_pending(project)


def preview(project, only=()):
    version = project.current()
    specs = version.parts()
    missing = set(only) - specs.keys()
    if missing:
        raise UserError("零件.yaml 沒有：" + ", ".join(sorted(missing)))
    folder = version.output / "預覽"
    folder.mkdir(parents=True, exist_ok=True)
    models, shapes, made, skipped = model.Models(version), {}, [], []
    with tempfile.TemporaryDirectory() as temp:
        for name, spec in specs.items():
            if spec.get("製程") in ("外購", "耗材") or (only and name not in only):
                continue
            stl = version.find_files(name).get("stl", [None])[0]
            if spec.get("模型"):
                shapes[name] = models.part(spec["模型"], name)["solid"]
                stl = pathlib.Path(temp) / f"{name}.stl"
                model.export_stl(shapes[name], stl)
            if stl is None:
                skipped.append(name)
                continue
            size = model.preview_png(stl, folder / f"{name}.png")
            made.append((folder / f"{name}.png", size))
        if not only and (version.models / "整機.py").is_file():
            stl = pathlib.Path(temp) / "assembly.stl"
            model.export_stl(models.assembly(shapes).toCompound(), stl)
            made.append((folder / "整機.png", model.preview_png(stl, folder / "整機.png")))
    return made, skipped
