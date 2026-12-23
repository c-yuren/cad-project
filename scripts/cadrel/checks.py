"""專案檢查。同時決定發布時每個料件要用哪個檔案。"""
import re
from collections import Counter

from .common import LFS_HINT, Finding, is_lfs_pointer, rules, sha256
from .geometry import inspect

NEVER_WAIVE = {"BANNED_MATERIAL", "REV_NOT_BUMPED", "WITHDRAWN_REV", "RELEASE_TAMPERED",
               "BAD_ID", "DUPLICATE_ID", "BAD_REV", "FILE_INVALID"}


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


def released_index(releases):
    """(料號, 版次) -> 第一次發布時的紀錄。"""
    index = {}
    for rel in releases:
        for part in rel.manifest["parts"]:
            index.setdefault((part["id"], part["rev"]), (rel, part))
    return index


def fits(size, limit):
    return all(s <= l + 1e-6 for s, l in zip(sorted(size), sorted(limit)))


class Result:
    def __init__(self):
        self.findings, self.parts, self.waived = [], [], []

    @property
    def errors(self):
        return [f for f in self.findings if f.level == "error"]


def check_project(project):
    cfg = rules()
    result = Result()
    add = result.findings.append
    releases = project.releases()
    released = released_index(releases)
    params = project.params()
    values = params.get("values") or {}
    withdrawn = {(i, r) for rel in releases for i, r in (rel.withdrawn.get("parts") or [])}
    parts = project.parts()

    for rel in releases:
        if rel.tampered():
            add(Finding("error", "RELEASE_TAMPERED", rel.name,
                        "已發布檔案被改動或遺失：" + ", ".join(rel.tampered())))
    for child in project.root.iterdir():
        if child.is_dir() and not child.name.startswith(".") and child.name not in cfg["folders"]:
            add(Finding("warn", "UNKNOWN_FOLDER", child.name, "不在規範的資料夾內"))
    native = project.design / "native"
    if native.is_dir():
        for path in native.rglob("*"):
            rel = path.relative_to(native).parts
            if rel[0] != "legacy" and "OldVersions" not in rel and path.is_file() \
                    and re.search(cfg["naming"]["version_words"], path.stem):
                add(Finding("warn", "VERSION_NAME", path.relative_to(project.root).as_posix(),
                            "檔名含版本字樣，版本請交給 Git 與版次欄位"))
    if params.get("kerf_compensation") not in ("cad", "laser_software", "none") \
            and any(p.get("category") == "L" for p in parts):
        add(Finding("error", "KERF_UNDECLARED", "params.yaml",
                    "kerf_compensation 需填 cad、laser_software 或 none"))

    counts = Counter(str(p.get("id")) for p in parts)
    for pid, n in counts.items():
        if n > 1:
            add(Finding("error", "DUPLICATE_ID", pid, "料號重複"))
    files = {}
    for rel, path, kind, pid in project.exchange_files():
        if kind == "manual":
            continue
        if not kind or not pid:
            add(Finding("warn", "UNKNOWN_FILE", rel, "檔名對不到料號或格式不支援，不會發布"))
        else:
            files.setdefault((pid, kind), []).append((rel, path))
    exports = project.exports()

    for part in parts:
        if part.get("status") == "obsolete":
            continue
        _check_part(project, part, cfg, files, exports, released, releases,
                    values, withdrawn, result)

    by_id = {str(p.get("id")): p for p in parts}
    for (pid, kind), found in files.items():
        part = by_id[pid]
        spec = cfg["categories"].get(part.get("category"), {"required": [], "optional": []})
        used = spec["required"] + spec["optional"] + (["drawing"] if part.get("drawing_required") else [])
        if part.get("status") == "obsolete" or kind not in used:
            for rel, _ in found:
                add(Finding("warn", "UNUSED_FILE", rel, "料件已停用或此類別不使用這種檔案，不會發布"))

    waivers = {str(p.get("id")): p.get("waivers") or {} for p in parts}
    kept = []
    for f in result.findings:
        reason = waivers.get(f.target.split("/")[0], {}).get(f.code)
        if f.level == "error" and reason and f.code not in NEVER_WAIVE:
            result.waived.append({"part": f.target, "code": f.code, "reason": str(reason)})
            f = Finding("warn", f.code, f.target, f"{f.message}（已豁免：{reason}）")
        kept.append(f)
    result.findings = kept
    return result


def _check_part(project, part, cfg, files, exports, released, releases, values, withdrawn, result):
    pid = str(part.get("id"))

    def add(level, code, msg, target=pid):
        result.findings.append(Finding(level, code, target, msg))

    category, rev, name = part.get("category"), part.get("rev"), part.get("name")
    match = re.fullmatch(rf"{project.code}-([APLB])-\d{{3}}(-\d+)?", pid)
    if not match or match.group(1) != category:
        add("error", "BAD_ID", f"料號需為 {project.code}-<類別>-001 格式，且類別與 category 一致")
        return
    if not isinstance(rev, str) or not re.fullmatch(cfg["naming"]["revision"], rev):
        add("error", "BAD_REV", '版次需為大寫字母；請加引號，例如 rev: "A"')
        return
    if not isinstance(name, str) or not name or any(c in cfg["naming"]["forbidden_chars"] for c in name):
        add("error", "BAD_NAME", "名稱不可空白，且不可含空格或 " + cfg["naming"]["forbidden_chars"].strip())
        return
    qty = part.get("qty")
    if type(qty) is not int or qty < 1:
        add("error", "BAD_QTY", "qty 需為正整數")
        return
    if category in "PL" and not part.get("material"):
        add("error", "NO_MATERIAL", "缺少材料")
    if category == "L":
        result.findings.extend(material_findings(part.get("material"), pid))
        if not isinstance(part.get("thickness_mm"), (int, float)):
            add("error", "NO_THICKNESS", "雷切件需填實測板厚 thickness_mm")
    if category in "PL":
        profile = part.get("profile")
        if not profile:
            add("warn", "NO_PROFILE", "未指定機台設定 profile")
        elif project.profile(profile) is None:
            add("error", "NO_PROFILE", f"找不到 profiles/{profile}.yaml")
    if part.get("origin") == "downloaded" and not (part.get("license") and part.get("origin_url")):
        add("error", "NO_LICENSE", "下載的模型需填 license 與 origin_url")
    if part.get("verified") is False:
        add("error", "UNVERIFIED", "整理舊專案帶入的料件，核對檔案與版次後改成 verified: true")
    if (pid, rev) in withdrawn:
        add("error", "WITHDRAWN_REV", f"版次 {rev} 已隨作廢版本列為有錯，請升版")

    used_params = part.get("params") or []
    for key in used_params:
        if values.get(key) is None:
            add("error", "NO_PARAM", f"params.yaml 沒有 {key} 的值")

    source_path, source_hash = project.source_of(part)
    if source_path is not None and source_hash is None:
        add("error", "NO_SOURCE_FILE", f"找不到原始檔 01_design/{part.get('source')}")
    elif source_path is not None and is_lfs_pointer(source_path):
        add("error", "FILE_INVALID", f"原始檔{LFS_HINT}")
    elif not part.get("source") and category != "B":
        add("warn", "NO_SOURCE", "未登記原始檔或雲端連結")

    old_rel, old = released.get((pid, rev), (None, None))
    if old:
        changed = [k for k in used_params
                   if old_rel.manifest["params"].get(k) != values.get(k)]
        if changed:
            add("error", "PARAM_CHANGED",
                f"{old_rel.name} 之後參數 {', '.join(changed)} 改了；請升版並重新匯出")
        for key in ("material", "thickness_mm"):
            if old.get(key) != part.get(key):
                add("error", "PART_CHANGED", f"{key} 與已發布的版次 {rev} 不同，請升版")
    for (other_id, other_rev), (other_rel, other) in released.items():
        if other_id == pid and other["name"] != name:
            add("warn", "ID_REUSED", f"{other_rel.name} 中此料號名稱為 {other['name']}")
            break

    spec = cfg["categories"][category]
    required = list(spec["required"])
    if part.get("drawing_required") and "drawing" not in required:
        required.append("drawing")
    selected = {}
    for kind in dict.fromkeys(required + spec["optional"]):
        target = f"{pid}/{kind}"
        candidates = files.get((pid, kind), [])
        if len(candidates) > 1:
            add("error", "AMBIGUOUS_FILE", "同一料件有多個檔案：" + ", ".join(c[0] for c in candidates), target)
            continue
        prior = next((f for f in old["files"] if f["kind"] == kind), None) if old else None
        chosen = None
        if candidates:
            rel, path = candidates[0]
            findings, info, fingerprint = inspect(kind, path, target)
            result.findings.extend(findings)
            record = exports.get(rel)
            if not record or record.get("sha256") != sha256(path):
                add("error", "NOT_IMPORTED", "檔案是新的或改過了，請執行 import", target)
            elif record.get("rev") != rev:
                add("error", "REEXPORT", f"版次已是 {rev}，此檔匯出於版次 {record.get('rev')}", target)
            elif record.get("source_sha256") != source_hash \
                    or record.get("source_version") != part.get("source_version"):
                add("error", "STALE_SOURCE", "原始檔在匯出後有變動，請重新匯出並 import", target)
            if prior:
                if fingerprint != prior["fingerprint"]:
                    add("error", "REV_NOT_BUMPED",
                        f"內容與 {old_rel.name} 的版次 {rev} 不同。有改就升版；沒改就移除此檔以沿用已發布版本", target)
                chosen = {"path": old_rel.path / prior["path"], "fingerprint": prior["fingerprint"],
                          "info": info, "reused_from": old_rel.name, "source_sha256": source_hash}
            else:
                chosen = {"path": path, "fingerprint": fingerprint, "info": info,
                          "reused_from": None, "source_sha256": source_hash}
                if any(f["fingerprint"] == fingerprint for (i, r), (_, p) in released.items()
                       if i == pid and r != rev for f in p["files"] if f["kind"] == kind):
                    add("warn", "SAME_GEOMETRY", "版次升了，但內容與舊版次相同", target)
        elif prior:
            if source_hash != prior.get("source_sha256"):
                add("error", "STALE_SOURCE", f"原始檔在 {old_rel.name} 之後有變動，請重新匯出", target)
            path = old_rel.path / prior["path"]
            if path.is_file():
                chosen = {"path": path, "fingerprint": prior["fingerprint"],
                          "info": {"size_mm": prior.get("size_mm")}, "reused_from": old_rel.name,
                          "source_sha256": prior.get("source_sha256")}
        elif kind in required:
            add("error", "MISSING_FILE", f"缺少 {kind} 檔", target)
        if chosen:
            selected[kind] = chosen
            _check_size(project, part, kind, chosen["info"].get("size_mm"), add, target)
    result.parts.append((part, selected))


def _check_size(project, part, kind, size, add, target):
    if not size:
        return
    if kind == "stl":
        limit = project.config.get("build_volume_mm")
        if limit and not fits(size, limit):
            add("error", "TOO_LARGE", f"外框 {_fmt(size)} 超過列印範圍 {_fmt(limit)}", target)
        expected = part.get("expected_size_mm")
        if expected and any(abs(a - b) > max(0.5, 0.01 * b) for a, b in zip(sorted(size), sorted(expected))):
            add("error", "SIZE_MISMATCH", f"外框 {_fmt(size)} 與 expected_size_mm {_fmt(expected)} 不符", target)
    if kind == "dxf":
        limit = project.config.get("laser_bed_mm")
        if limit and not fits(size, limit):
            add("error", "TOO_LARGE", f"外框 {_fmt(size)} 超過雷切範圍 {_fmt(limit)}", target)


def _fmt(size):
    return " x ".join(f"{v:.1f}" for v in size)
