#!/usr/bin/env python3
"""cad-release：畫圖 -> 出版 -> 製作 -> 改版。用法：python cad_release.py <指令> --project <專案>"""
import argparse
import json
import pathlib
import shutil
import sys

from cadrel import publish, versions
from cadrel.common import SKILL_ROOT, UserError, rules, save_yaml
from cadrel.project import DRAFT, PUBLISHED, VERSION_DIR, Project


def cmd_init(a):
    root = pathlib.Path(a.project).resolve()
    if (root / "專案.yaml").exists():
        raise UserError("這裡已經是專案資料夾")
    if root.is_dir() and any(VERSION_DIR.match(p.name) and p.is_dir() for p in root.iterdir()):
        raise UserError("這裡已經有版本資料夾")
    template = SKILL_ROOT / "templates"
    names = {"gitignore": ".gitignore", "gitattributes": ".gitattributes"}
    targets = [(p, root / p.relative_to(template).parent / names.get(p.name, p.name))
               for p in sorted(template.rglob("*")) if p.is_file()]
    clash = [str(t) for _, t in targets if t.exists()]
    if clash:
        raise UserError("不覆蓋既有檔案：" + ", ".join(clash))
    for source, target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    config = (root / "專案.yaml").read_text(encoding="utf-8")
    name = json.dumps(a.name or root.name, ensure_ascii=False)
    (root / "專案.yaml").write_bytes(config.replace("名稱: 專案名稱", f"名稱: {name}").encode("utf-8"))
    for folder in ("舊版本", "文件/測試紀錄", "文件/參考資料", "V1.0/輸出", "V1.0/模型/共用"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    save_yaml(root / "V1.0" / "設定" / "版本.yaml", {"版本": "V1.0", "狀態": DRAFT})
    print(f"已建立 {root}，目前版本 V1.0（草稿）")


def _print_findings(findings):
    for finding in findings:
        print(finding)


def _print_pending(rows):
    if not rows:
        print("沒有待製作的零件")
        return
    print("待製作：")
    for row in rows:
        print(f"  {row['製程']}  {row['零件']} {row['版本']} x {row['需製作數量']}（{row['原因']}）")


def cmd_preview(a):
    made, skipped = publish.preview(Project(a.project), a.parts or [])
    for path, size in made:
        print(f"預覽：{path}（{' x '.join(f'{v:.1f}' for v in size)} mm）")
    if skipped:
        print("沒有模型或 STL，無法預覽：", "、".join(skipped))


def cmd_check(a):
    findings = publish.check(Project(a.project))
    _print_findings(findings)
    errors = sum(f.level == "error" for f in findings)
    print(f"錯誤 {errors}，警告 {len(findings) - errors}")
    return 2 if errors else 0


def cmd_publish(a):
    project = Project(a.project)
    build, lines, rows = publish.publish(project, a.reason, a.compatible or [])
    _print_findings(build.findings)
    version = project.current()
    print(f"已出版 {version.name}：{version.output}")
    for line in lines or ["內容與上一版相同"]:
        print(" -", line)
    _print_pending(rows)
    print(f"接著提交並標記：git add -A && git commit -m \"{version.name}\" && git tag {version.name}")


def cmd_made(a):
    if bool(a.part) == a.all:
        raise UserError("指定 --part 名稱，或 --all")
    new, rows = publish.record_made(Project(a.project), a.part, a.qty, a.version, a.note, a.all)
    for row in new:
        print(f"記錄：{row['零件']} {row['版本']} x {row['數量']}")
    _print_pending(rows)


def cmd_new(a):
    version, changed = versions.new_version(Project(a.project), a.major)
    print(f"目前版本改為 {version.name}（草稿）：{version.path}")
    if changed:
        print("注意：上一版出版後這些檔案已被改過，備份裡是改過的內容（原狀可從 Git tag 取回）：")
        for rel in changed:
            print("  ", rel)


def cmd_discard(a):
    if not a.yes:
        raise UserError("放棄草稿需要使用者確認後加 --yes")
    trash, base = versions.discard(Project(a.project))
    print(f"已回到 {base}。放棄的草稿移到 {trash}")


def cmd_rollback(a):
    version = versions.rollback(Project(a.project), a.version)
    print(f"已用 {a.version} 的內容開草稿 {version.name}；確認後出版")


def cmd_reject(a):
    versions.reject(Project(a.project), a.version, a.reason)
    print(f"{a.version} 已註記不採用（資料夾保留）")


def cmd_status(a):
    project = Project(a.project)
    current = project.current()
    for version in project.versions():
        mark = "目前" if version.path == current.path else "舊版"
        note = f"  不採用：{version.info['不採用']}" if version.info.get("不採用") else ""
        print(f"{version.name} [{mark}] {version.state} {version.info.get('原因', '')}{note}")
    if current.state == PUBLISHED and versions.modified_since_publish(current):
        print("警告：目前版本出版後被改過。修改前應先執行 new")
    if versions.needs_tidy(current):
        print("提示：目前版本是舊的資料夾結構，可用 tidy 整理")
    published = project.published()
    if published:
        _print_pending(publish.pending(project, published[-1].manifest["零件"]))


def cmd_tidy(a):
    version, moves, renamed = versions.tidy(Project(a.project), a.keep_name)
    if not moves:
        print(f"{version.name} 已經是整理好的結構")
        return
    for source, target in moves:
        print(f"  {source.relative_to(version.path).as_posix()} -> {target.relative_to(version.path).as_posix()}")
    if renamed:
        print(f"總組立已改名：{renamed} -> 整機.iam。有圖面或其他組立參照舊檔名的話，請在 Inventor 重新指定")
    if any((version.path / "模型").rglob("*.iam")):
        print("請用 Inventor 開啟總組立，確認零件都抓得到且路徑在這個版本資料夾內")


def cmd_verify(a):
    report = versions.verify(Project(a.project))
    for name, bad in report.items():
        print(name, "OK" if not bad else "被改動或遺失：" + ", ".join(bad))
    return 2 if any(report.values()) else 0


def build_parser():
    parser = argparse.ArgumentParser(description="畫圖 -> 出版 -> 製作 -> 改版")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def command(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--project", default=".", help="專案資料夾")
        p.set_defaults(fn=fn)
        return p

    command("init", cmd_init, "開新專案").add_argument("--name", default="")
    command("preview", cmd_preview, "產生預覽圖").add_argument("--parts", nargs="+")
    command("check", cmd_check, "只檢查，不出版")
    p = command("publish", cmd_publish, "出版目前版本")
    p.add_argument("--reason", required=True)
    p.add_argument("--compatible", nargs="+", metavar="零件", help="改了但舊件可沿用")
    p = command("made", cmd_made, "記錄已做好的零件")
    p.add_argument("--part")
    p.add_argument("--qty", type=int)
    p.add_argument("--version")
    p.add_argument("--note", default="")
    p.add_argument("--all", action="store_true", help="待製作全部做好")
    command("new", cmd_new, "備份並開新版").add_argument("--major", action="store_true")
    command("discard", cmd_discard, "放棄草稿").add_argument("--yes", action="store_true")
    command("rollback", cmd_rollback, "用舊版內容開新版").add_argument("version")
    p = command("reject", cmd_reject, "註記某版不採用")
    p.add_argument("version")
    p.add_argument("--reason", required=True)
    command("status", cmd_status, "版本與待製作")
    command("tidy", cmd_tidy, "整理成 模型/輸出/設定 結構").add_argument("--keep-name", action="store_true",
                                                                help="總組立不改名為 整機.iam")
    command("verify", cmd_verify, "核對已出版檔案")
    return parser


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        rules()
        return args.fn(args) or 0
    except (UserError, OSError) as exc:
        print("ERROR:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
