"""共用工具：YAML、雜湊、檢查結果、CSV。"""
import csv
import hashlib
import pathlib
from dataclasses import dataclass, asdict
from datetime import datetime, timezone

import yaml

SKILL_ROOT = pathlib.Path(__file__).resolve().parents[2]


class UserError(Exception):
    """可預期的錯誤，訊息直接給使用者看。"""


@dataclass
class Finding:
    level: str      # error | warn
    code: str
    target: str
    message: str

    def __str__(self):
        return f"{'ERROR' if self.level == 'error' else 'WARN '} [{self.code}] {self.target}: {self.message}"

    def as_dict(self):
        return asdict(self)


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_yaml(path, default=None):
    path = pathlib.Path(path)
    if not path.is_file():
        if default is not None:
            return default
        raise UserError(f"找不到 {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except yaml.YAMLError as exc:
        raise UserError(f"{path} 格式錯誤：{exc}") from exc
    if data is None:
        return default if default is not None else {}
    if not isinstance(data, dict):
        raise UserError(f"{path} 最外層必須是欄位對照（key: value）")
    return data


def save_yaml(path, data, header=""):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes((header + text).encode("utf-8"))
    temp.replace(path)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def is_lfs_pointer(path):
    with open(path, "rb") as f:
        return f.read(42) == b"version https://git-lfs.github.com/spec/v1"


LFS_HINT = "只有 Git LFS 指標，沒有實際內容。請執行 git lfs install 再 git lfs pull"


def rules():
    return load_yaml(SKILL_ROOT / "rules" / "rules.yaml")


def kind_of(path):
    suffix = pathlib.Path(path).suffix.lower()
    for kind, spec in rules()["kinds"].items():
        if suffix in spec["ext"]:
            return kind
    return None


def inside(base, path):
    """path 解析後是否位於 base 之內。"""
    try:
        pathlib.Path(path).resolve().relative_to(pathlib.Path(base).resolve())
        return True
    except ValueError:
        return False


def _escape(value):
    # 避免 Excel 把以 = + - @ 開頭的文字當公式
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def _unescape(value):
    if value[:1] == "'" and value[1:2] in ("=", "+", "-", "@"):
        return value[1:]
    return value


def write_csv(path, headers, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows([[_escape(v) for v in row] for row in rows])


def read_csv(path):
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            return [{k: _unescape(v or "") for k, v in row.items() if k} for row in csv.DictReader(f)]
    except UnicodeDecodeError as exc:
        raise UserError(f"{path} 不是 UTF-8。Excel 請另存為「CSV UTF-8」") from exc
    except OSError as exc:
        raise UserError(f"無法讀取 {path}：{exc}") from exc
