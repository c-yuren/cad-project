"""讀取專案資料、已發布版本，以及匯入手動匯出檔。"""
import json
import pathlib
import re

from .common import LFS_HINT, UserError, inside, is_lfs_pointer, kind_of, load_yaml, now, rules, save_yaml, sha256

EXPORTS_HEADER = "# 由 import 指令維護，請勿手動修改\n"
RELEASE_DIR = re.compile(r"^R(\d{2,})(_WITHDRAWN)?$")


class Release:
    def __init__(self, path, number):
        self.path, self.number = path, number
        self.name = f"R{number:02d}"
        self.withdrawn = load_yaml(path / "WITHDRAWN.yaml", default={})
        self.is_withdrawn = (path / "WITHDRAWN.yaml").is_file()
        try:
            self.manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise UserError(f"{path} 的 manifest.json 遺失或損毀") from exc

    def parts(self):
        return {p["id"]: p for p in self.manifest["parts"]}

    def tampered(self):
        bad = []
        for rel, digest in self.manifest["files"].items():
            file = self.path / rel
            if file.is_file() and is_lfs_pointer(file):
                bad.append(f"{rel}（{LFS_HINT}）")
            elif not file.is_file() or sha256(file) != digest:
                bad.append(rel)
        return bad


class Project:
    def __init__(self, root):
        self.root = pathlib.Path(root).resolve()
        if not (self.root / "project.yaml").is_file():
            raise UserError(f"{self.root} 不是專案資料夾（缺少 project.yaml）")
        self.config = load_yaml(self.root / "project.yaml")
        code = self.config.get("code")
        if not isinstance(code, str) or not re.fullmatch(rules()["naming"]["project_code"], code):
            raise UserError("project.yaml 的 code 需為 2–8 碼大寫英數字，且以字母開頭")
        self.code = code
        self.design = self.root / "01_design"
        self.exchange = self.design / "exchange"
        self.release_root = self.root / "02_release"

    def parts(self):
        data = load_yaml(self.root / "parts.yaml")
        parts = data.get("parts") or []
        if not isinstance(parts, list) or not all(isinstance(p, dict) for p in parts):
            raise UserError("parts.yaml 的 parts 必須是料件清單")
        return parts

    def params(self):
        return load_yaml(self.root / "params.yaml", default={})

    def profile(self, name):
        if not name or not isinstance(name, str) or not re.fullmatch(r"[\w\-.]+", name):
            return None
        path = self.root / "profiles" / f"{name}.yaml"
        return load_yaml(path) if path.is_file() else None

    def releases(self):
        found = []
        for folder in (self.release_root, self.release_root / "_archive"):
            if not folder.is_dir():
                continue
            for child in folder.iterdir():
                match = RELEASE_DIR.match(child.name)
                if child.is_dir() and match:
                    found.append(Release(child, int(match.group(1))))
        return sorted(found, key=lambda r: r.number)

    def source_of(self, part):
        """回傳 (路徑或 None, 雜湊或 None)。網址不算本機檔案。"""
        source = part.get("source")
        if not isinstance(source, str) or not source or "://" in source:
            return None, None
        path = self.design / source
        if not inside(self.design, path) or not path.is_file():
            return path, None
        return path, sha256(path)

    def exports(self):
        return load_yaml(self.design / "exports.yaml", default={}).get("files") or {}

    def exchange_files(self):
        """回傳 [(相對於 01_design 的路徑, 完整路徑, 種類, 料件 id 或 None)]。"""
        ids = sorted((str(p.get("id")) for p in self.parts()), key=len, reverse=True)
        out = []
        if not self.exchange.is_dir():
            return out
        for path in sorted(self.exchange.rglob("*")):
            if not path.is_file() or path.name.startswith(".") or path.is_symlink():
                continue
            rel = path.relative_to(self.design).as_posix()
            kind = kind_of(path)
            if path.relative_to(self.exchange).parts[0] == "manual":
                out.append((rel, path, "manual", None))
                continue
            part = next((i for i in ids if path.stem == i or path.stem.startswith(i + "_")), None)
            out.append((rel, path, kind, part))
        return out

    def import_exports(self, confirm_unchanged=()):
        """記錄匯出檔對應的版次與原始檔雜湊。

        檔案內容沒變時保留舊紀錄，避免沒有重新匯出就被當成最新版。
        """
        parts = {str(p.get("id")): p for p in self.parts()}
        old, new, messages = self.exports(), {}, []
        confirmed = {pathlib.Path(c).name for c in confirm_unchanged}
        for rel, path, kind, part_id in self.exchange_files():
            if kind == "manual":
                continue
            if not kind or not part_id:
                messages.append(f"略過（檔名對不到料號或格式不支援）：{rel}")
                continue
            part, digest = parts[part_id], sha256(path)
            record = {"part": part_id, "kind": kind, "sha256": digest, "rev": part.get("rev"),
                      "source_sha256": self.source_of(part)[1],
                      "source_version": part.get("source_version"), "imported_at": now()}
            previous = old.get(rel)
            if previous and previous.get("sha256") == digest and previous.get("part") == part_id:
                changed = any(previous.get(k) != record[k]
                              for k in ("rev", "source_sha256", "source_version"))
                if not changed or path.name not in confirmed:
                    new[rel] = previous
                    if changed:
                        messages.append(f"未更新（檔案內容沒變，但版次或原始檔已變）：{rel}\n"
                                        f"    請重新匯出；若確定重匯後內容相同，加 --confirm-unchanged {path.name}")
                    continue
            new[rel] = record
            messages.append(f"匯入：{rel} -> {part_id} 版次 {record['rev']}")
        save_yaml(self.design / "exports.yaml", {"schema_version": 1, "files": new}, EXPORTS_HEADER)
        return messages
