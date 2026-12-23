"""發布、作廢、試作。"""
import json
import pathlib
import re
import shutil

from .checks import check_project, material_findings
from .common import UserError, load_yaml, now, rules, save_yaml, sha256
from .lists import build_rows, release_name, write_lists


def _changelog(project, text):
    path = project.root / "CHANGELOG.md"
    old = path.read_text(encoding="utf-8") if path.is_file() else "# 變更紀錄\n"
    head, sep, tail = old.partition("\n## ")
    body = head.rstrip("\n") + "\n\n" + text.rstrip("\n") + "\n"
    if sep:
        body += "\n## " + tail
    path.write_bytes(body.encode("utf-8"))


def release(project, approved_by, reason, checklist_confirmed):
    if not approved_by.strip() or not reason.strip():
        raise UserError("需要核准人與變更原因")
    if not checklist_confirmed:
        raise UserError("請先逐項完成 specs/release-checklist.md 並由使用者確認，再加 --checklist-confirmed")
    result = check_project(project)
    if result.errors:
        raise UserError("檢查未通過：\n" + "\n".join(str(f) for f in result.errors))
    if not result.parts:
        raise UserError("parts.yaml 沒有可發布的料件")

    releases = project.releases()
    number = releases[-1].number + 1 if releases else 1
    name = f"R{number:02d}"
    previous = next((r for r in reversed(releases) if not r.is_withdrawn), None)
    previous_parts = previous.parts() if previous else {}
    params = project.params()
    temp = project.release_root / f".tmp-{name}"
    if temp.exists():
        raise UserError(f"發現未完成的發布暫存 {temp}，確認後刪除再重試")
    temp.mkdir(parents=True)
    try:
        records = []
        for part, selected in result.parts:
            files = []
            for kind, chosen in selected.items():
                folder = rules()["kinds"][kind]["folder"]
                filename = release_name(part, kind, chosen["path"].suffix.lower())
                dest = temp / folder / filename
                dest.parent.mkdir(exist_ok=True)
                shutil.copyfile(chosen["path"], dest)
                files.append({"kind": kind, "path": f"{folder}/{filename}", "sha256": sha256(dest),
                              "fingerprint": chosen["fingerprint"],
                              "source_sha256": chosen["source_sha256"],
                              "size_mm": chosen["info"].get("size_mm"),
                              "reused_from": chosen["reused_from"]})
            records.append({**{k: part.get(k) for k in
                               ("id", "name", "category", "rev", "qty", "material", "thickness_mm")},
                            "params": part.get("params") or [], "files": files})
        for rel, path, kind, _ in project.exchange_files():
            if kind == "manual":
                dest = temp / "manual" / path.relative_to(project.exchange / "manual")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, dest)
        tables = build_rows(project, result.parts, previous_parts)
        write_lists(temp / "lists", project, name, tables, approved_by)
        manifest = {
            "schema_version": 1, "project": project.code, "release": name, "created_at": now(),
            "approved_by": approved_by, "reason": reason, "checklist_confirmed": True,
            "params": params.get("values") or {},
            "kerf_compensation": params.get("kerf_compensation"),
            "waivers": result.waived,
            "warnings": [str(f) for f in result.findings if f.level == "warn"],
            "parts": records,
            "files": {p.relative_to(temp).as_posix(): sha256(p)
                      for p in sorted(temp.rglob("*")) if p.is_file()},
        }
        (temp / "manifest.json").write_bytes(
            (json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n").encode("utf-8"))
    except BaseException:
        shutil.rmtree(temp, ignore_errors=True)
        raise

    archive = project.release_root / "_archive"
    for old in releases:
        if old.path.parent == project.release_root:
            archive.mkdir(exist_ok=True)
            old.path.rename(archive / old.path.name)
    final = project.release_root / name
    temp.rename(final)

    lines = [f"## {name} — {now()[:10]}", "", f"- 原因：{reason}", f"- 核准：{approved_by}"]
    for part, _ in result.parts:
        old = previous_parts.get(part["id"])
        if not old:
            lines.append(f"- 新增 {part['id']} {part['name']}（{part['rev']}）")
        elif old["rev"] != part["rev"]:
            lines.append(f"- 改版 {part['id']} {part['name']}（{old['rev']} → {part['rev']}）")
        elif old["qty"] != part["qty"]:
            lines.append(f"- 數量 {part['id']} {old['qty']} → {part['qty']}")
    for pid in previous_parts.keys() - {p["id"] for p, _ in result.parts}:
        lines.append(f"- 作廢 {pid}")
    _changelog(project, "\n".join(lines))
    return final, result


def withdraw(project, name, by, reason, parts=()):
    if not by.strip() or not reason.strip():
        raise UserError("需要作廢人與原因")
    target = next((r for r in project.releases() if r.name == name), None)
    if not target:
        raise UserError(f"找不到版本 {name}")
    if target.is_withdrawn:
        raise UserError(f"{name} 已經作廢")
    known = target.parts()
    unknown = [p for p in parts if p not in known]
    if unknown:
        raise UserError(f"{name} 沒有料號：{', '.join(unknown)}")
    save_yaml(target.path / "WITHDRAWN.yaml",
              {"withdrawn_at": now(), "by": by, "reason": reason,
               "parts": [[p, known[p]["rev"]] for p in parts]})
    dest = target.path.with_name(f"{name}_WITHDRAWN")
    target.path.rename(dest)
    _changelog(project, f"## {name} 作廢 — {now()[:10]}\n\n- 原因：{reason}\n- 作廢人：{by}")
    return dest


def verify(project):
    return {r.name: r.tampered() for r in project.releases()}


def trial(project, ids, note):
    parts = {str(p.get("id")): p for p in project.parts()}
    ids = ids or list(parts)
    missing = [i for i in ids if i not in parts]
    if missing:
        raise UserError("找不到料號：" + ", ".join(missing))
    banned = [f for i in ids if parts[i].get("category") == "L"
              for f in material_findings(parts[i].get("material"), i) if f.level == "error"]
    if banned:
        raise UserError("\n".join(map(str, banned)))
    picked = [(path, pid, kind) for _, path, kind, pid in project.exchange_files()
              if pid in ids and kind]
    if not picked:
        raise UserError("exchange/ 裡沒有這些料件的檔案")
    root = project.root / "03_trial"
    numbers = [int(m.group(1)) for p in (root.iterdir() if root.is_dir() else [])
               if (m := re.fullmatch(r"T(\d+)", p.name))]
    folder = root / f"T{max(numbers, default=0) + 1:03d}"
    folder.mkdir(parents=True)
    for path, pid, _ in picked:
        part = parts[pid]
        shutil.copyfile(path, folder / f"{pid}_{part.get('rev')}_{part.get('name')}_DRAFT{path.suffix.lower()}")
    save_yaml(folder / "trial.yaml",
              {"status": "DRAFT", "created_at": now(), "note": note,
               "parts": [{"id": i, "rev": parts[i].get("rev")} for i in ids],
               "params": project.params().get("values") or {}, "result": None})
    return folder
