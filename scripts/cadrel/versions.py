"""版本管理：開新版、放棄、退回、不採用、核對。"""
import shutil
import time

from .common import UserError, is_lfs_pointer, now, save_yaml, sha256
from .project import DRAFT, OUTPUT, PUBLISHED, Version, version_key
from .publish import _changelog


def _next(name, major):
    big, small = version_key(name)
    return f"V{big + 1}.0" if major else f"V{big}.{small + 1}"


def _rename(source, target):
    try:
        source.rename(target)
    except PermissionError as exc:
        raise UserError(f"無法搬移 {source.name}，請先關閉 Inventor 或其他開著它的程式") from exc


def _ignore(directory, names):
    return [n for n in names if n in ("__pycache__",)]


def modified_since_publish(version):
    """已出版版本中，出版後被改過的來源檔。"""
    before = (version.manifest or {}).get("sources", {})
    after = version.source_files()
    return sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


def _advance(project, current, target, content):
    """把目前版本存到舊版本，並以 content 的內容建立草稿 target。"""
    project.old.mkdir(exist_ok=True)
    backup, new = project.old / current.name, project.root / target
    if backup.exists() or new.exists() or (project.old / target).exists():
        raise UserError(f"{current.name} 或 {target} 已經存在，請先檢查舊版本資料夾")
    temp = project.root / f".tmp-{target}"
    if temp.exists():
        shutil.rmtree(temp)
    shutil.copytree(content.path, temp, ignore=_ignore)
    shutil.rmtree(temp / OUTPUT, ignore_errors=True)
    (temp / OUTPUT).mkdir()
    save_yaml(temp / "版本.yaml",
              {"版本": target, "狀態": DRAFT, "前版": current.name, "基於": content.name})
    try:
        _rename(current.path, backup)
    except UserError:
        shutil.rmtree(temp)
        raise
    temp.rename(new)
    return Version(new)


def new_version(project, major=False):
    current = project.current()
    if current.state == PUBLISHED:
        changed = modified_since_publish(current)
        return _advance(project, current, _next(current.name, major), current), changed
    if not major:
        raise UserError(f"{current.name} 還是草稿，直接修改即可，不用開新版")
    base = current.info.get("前版")
    if not base:
        raise UserError("這是第一個版本，直接出版即可")
    if version_key(current.name)[0] > version_key(base)[0]:
        raise UserError(f"{current.name} 已經是大版號的草稿")
    target = _next(base, True)
    _rename(current.path, project.root / target)
    save_yaml(project.root / target / "版本.yaml", {**current.info, "版本": target})
    return Version(project.root / target), []


def rollback(project, name):
    current = project.current()
    if current.state != PUBLISHED:
        raise UserError("目前是草稿，請先出版或 discard")
    target = next((v for v in project.versions() if v.name == name), None)
    if not target or target.state != PUBLISHED or target.path.parent != project.old:
        raise UserError(f"舊版本裡沒有已出版的 {name}")
    version = _advance(project, current, _next(current.name, False), target)
    _changelog(project, f"## {version.name} 草稿 — {now()[:10]}\n\n- 退回 {name} 的內容")
    return version


def discard(project):
    current = project.current()
    base = current.info.get("前版")
    if current.state != DRAFT or not base:
        raise UserError("只有出版過之後開的草稿可以放棄")
    previous = project.old / base
    if not previous.is_dir():
        raise UserError(f"找不到 {previous}")
    trash = project.old / "_放棄" / f"{current.name}_{time.strftime('%Y%m%d-%H%M%S')}"
    trash.parent.mkdir(exist_ok=True)
    _rename(current.path, trash)
    previous.rename(project.root / base)
    return trash, base


def reject(project, name, reason):
    version = next((v for v in project.versions() if v.name == name and v.state == PUBLISHED), None)
    if not version or not reason.strip():
        raise UserError(f"需要已出版的版本與原因：{name}")
    save_yaml(version.path / "版本.yaml", {**version.info, "不採用": reason})
    _changelog(project, f"## {name} 不採用 — {now()[:10]}\n\n- 原因：{reason}")


def verify(project):
    report = {}
    for version in project.published():
        bad = []
        for rel, digest in version.manifest["files"].items():
            path = version.output / rel
            if path.is_file() and is_lfs_pointer(path):
                bad.append(f"{rel}（只有 Git LFS 指標，請執行 git lfs pull）")
            elif not path.is_file() or sha256(path) != digest:
                bad.append(rel)
        report[version.name] = bad
    return report
