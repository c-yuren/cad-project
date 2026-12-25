"""專案結構：目前版本、舊版本、零件表、歷史紀錄。

<專案>/
  專案.yaml  V1.2/（目前版本：模型/ 輸出/ 設定/）  舊版本/  文件/
"""
import json
import pathlib
import re

from .common import UserError, inside, load_yaml, rules, sha256

VERSION_DIR = re.compile(r"^V(\d+)\.(\d+)$")
OUTPUT = "輸出"
MODELS = "模型"
SETTINGS = "設定"
SETTING_FILES = ["零件.yaml", "介面與參數.yaml", "版本.yaml"]
OLD = "舊版本"
DOCS = "文件"
DRAFT, PUBLISHED = "草稿", "已出版"


def version_key(name):
    match = VERSION_DIR.match(name)
    if not match:
        raise UserError(f"版本格式應為 V1.0：{name}")
    return int(match[1]), int(match[2])


class Project:
    def __init__(self, root):
        self.root = pathlib.Path(root).resolve()
        if not (self.root / "專案.yaml").is_file():
            raise UserError(f"{self.root} 不是專案資料夾（缺少 專案.yaml）")
        self.config = load_yaml(self.root / "專案.yaml")
        self.old = self.root / OLD
        self.docs = self.root / DOCS

    def current(self):
        found = [p for p in self.root.iterdir() if p.is_dir() and VERSION_DIR.match(p.name)]
        if len(found) != 1:
            names = ", ".join(sorted(p.name for p in found)) or "沒有"
            raise UserError(f"專案第一層應該只有一個版本資料夾，目前：{names}")
        return Version(found[0])

    def versions(self):
        """所有版本（目前與舊版本），由舊到新。不含 _放棄 與 歷史。"""
        paths = [p for base in (self.root, self.old) if base.is_dir()
                 for p in base.iterdir() if p.is_dir() and VERSION_DIR.match(p.name)]
        return sorted((Version(p) for p in paths), key=lambda v: version_key(v.name))

    def published(self):
        return [v for v in self.versions() if v.state == PUBLISHED and v.manifest]


class Version:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.name = self.path.name
        self.info = load_yaml(self.setting("版本.yaml"), default={})
        self.state = self.info.get("狀態", DRAFT)
        self.output = self.path / OUTPUT

    def setting(self, name):
        """設定/<name>；舊結構（放在版本第一層）也讀得到。"""
        new, old = self.path / SETTINGS / name, self.path / name
        return old if old.is_file() and not new.is_file() else new

    @property
    def models(self):
        """模型所在資料夾；舊結構就是版本資料夾本身。"""
        folder = self.path / MODELS
        return folder if folder.is_dir() else self.path

    @property
    def manifest(self):
        path = self.output / "manifest.json"
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise UserError(f"{path} 損毀") from exc

    def parts(self):
        data = load_yaml(self.setting("零件.yaml")).get("零件") or {}
        if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
            raise UserError("零件.yaml 的「零件」應為「名稱: {欄位}」")
        return {str(k): v for k, v in data.items()}

    def design_params(self):
        data = load_yaml(self.setting("介面與參數.yaml"), default={})
        return data.get("參數") or {}, data.get("切縫補償")

    def source_files(self):
        """版本資料夾內、輸出以外的檔案 -> 雜湊。"""
        out = {}
        for path in sorted(self.path.rglob("*")):
            rel = path.relative_to(self.path)
            if path.is_file() and not path.is_symlink() and rel.parts[0] != OUTPUT \
                    and rel.as_posix() not in ("版本.yaml", f"{SETTINGS}/版本.yaml") \
                    and "__pycache__" not in rel.parts \
                    and "OldVersions" not in rel.parts:
                out[rel.as_posix()] = sha256(path)
        return out

    def find_files(self, name):
        """找手動放入的匯出檔：<零件名>.stl/.dxf/.step/.pdf。回傳 {kind: [路徑]}。"""
        found = {}
        for path in sorted(self.path.rglob("*")):
            rel = path.relative_to(self.path)
            if rel.parts[0] == OUTPUT or path.is_symlink() or not path.is_file() or path.stem != name \
                    or "OldVersions" in rel.parts:
                continue
            for kind, spec in rules()["kinds"].items():
                if path.suffix.lower() in spec["ext"]:
                    found.setdefault(kind, []).append(path)
        return found

    def model_path(self, rel):
        path = self.models / str(rel)
        if not inside(self.path, path) or path.suffix.lower() != ".py" or not path.is_file():
            raise UserError(f"找不到模型檔 {self.name}/{rel}")
        return path
