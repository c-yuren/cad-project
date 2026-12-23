#!/usr/bin/env python3
"""cad-release 命令列入口。用法：python cad_release.py <指令> --project <專案資料夾>"""
import argparse
import json
import pathlib
import shutil
import sys

from cadrel import adopt, release as rel
from cadrel.checks import check_project
from cadrel.common import SKILL_ROOT, UserError, read_csv, rules
from cadrel.project import Project


def cmd_init(a):
    root = pathlib.Path(a.project).resolve()
    if (root / "project.yaml").exists():
        raise UserError("這裡已經是專案資料夾")
    template = SKILL_ROOT / "templates" / "project"
    names = {"gitignore": ".gitignore", "gitattributes": ".gitattributes"}
    lite_files = {"project.yaml", "parts.yaml", "params.yaml", "CHANGELOG.md", "gitignore", "gitattributes"}
    sources = [p for p in sorted(template.rglob("*")) if p.is_file()]
    if a.lite:
        sources = [p for p in sources if p.name in lite_files]
    targets = [(p, root / p.relative_to(template).parent / names.get(p.name, p.name)) for p in sources]
    clash = [str(t) for _, t in targets if t.exists()]
    if clash:
        raise UserError("不覆蓋既有檔案：" + ", ".join(clash))
    text = (template / "project.yaml").read_text(encoding="utf-8")
    text = text.replace("code: PRJ", f"code: {a.code}").replace("name: 專案名稱", f"name: {json.dumps(a.name or a.code, ensure_ascii=False)}")
    if a.lite:
        text = text.replace("mode: full", "mode: lite")
    for source, target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    (root / "project.yaml").write_bytes(text.encode("utf-8"))
    folders = ["01_design/exchange", "02_release"]
    if not a.lite:
        folders += ["00_docs", "01_design/native", "01_design/vendor", "03_trial", "04_production", "profiles"]
    for folder in folders:
        (root / folder).mkdir(parents=True, exist_ok=True)
    Project(root)
    print(f"已建立{'精簡' if a.lite else ''}專案：{root}")


def cmd_import(a):
    for message in Project(a.project).import_exports(a.confirm_unchanged):
        print(message)


def cmd_check(a):
    result = check_project(Project(a.project))
    if a.json:
        print(json.dumps([f.as_dict() for f in result.findings], ensure_ascii=False, indent=2))
    else:
        for finding in result.findings:
            print(finding)
        print(f"\n錯誤 {len(result.errors)}，警告 {len(result.findings) - len(result.errors)}："
              f"{'不可發布' if result.errors else '可以發布'}")
    return 2 if result.errors else 0


def cmd_release(a):
    folder, result = rel.release(Project(a.project), a.approved_by, a.reason, a.checklist_confirmed)
    for finding in result.findings:
        print(finding)
    print(f"已發布：{folder}")
    print(f"接著提交並標記：git add -A && git commit -m \"release {folder.name}\" && git tag {folder.name}")


def cmd_withdraw(a):
    print("已作廢：", rel.withdraw(Project(a.project), a.release, a.by, a.reason, a.parts or []))


def cmd_trial(a):
    print("已建立試作（DRAFT）：", rel.trial(Project(a.project), a.parts, a.note))


def cmd_verify(a):
    report = rel.verify(Project(a.project))
    for name, bad in report.items():
        print(name, "OK" if not bad else "被改動或遺失：" + ", ".join(bad))
    return 2 if any(report.values()) else 0


def cmd_status(a):
    project = Project(a.project)
    releases = project.releases()
    print(f"專案 {project.code}，料件 {len(project.parts())} 個")
    for r in releases:
        state = "作廢" if r.is_withdrawn else ("最新" if r.path.parent == project.release_root else "封存")
        print(f"{r.name} [{state}] {r.manifest['created_at'][:10]} {r.manifest['reason']}")
    if not releases:
        print("尚未發布")


def cmd_compare_bom(a):
    expected = {str(p.get("id")): p.get("qty") for p in Project(a.project).parts()
                if p.get("status") != "obsolete"}
    actual = {}
    for row in read_csv(a.csv):
        pid = (row.get("id") or row.get("料號") or "").strip()
        qty = (row.get("qty") or row.get("數量") or "").strip()
        if not pid or not qty.isdigit():
            raise UserError("CSV 需有 id（料號）與 qty（數量）欄，數量為整數")
        actual[pid] = actual.get(pid, 0) + int(qty)
    diffs = [(i, expected.get(i), actual.get(i)) for i in sorted(expected.keys() | actual.keys())
             if expected.get(i) != actual.get(i)]
    for pid, mine, theirs in diffs:
        print(f"{pid}: parts.yaml={mine} CAD={theirs}")
    print("一致" if not diffs else f"{len(diffs)} 項不一致")
    return 2 if diffs else 0


def cmd_adopt_scan(a):
    plan, rows = adopt.scan(a.source, a.out, Project(a.project))
    copies = sum(r["action"] == "copy" for r in rows)
    print(f"掃描完成（舊資料夾未改動）：{copies} 列複製、{len(rows) - copies} 列略過")
    print(f"請檢查並修改計畫：{plan}")


def cmd_adopt_apply(a):
    copied, added = adopt.apply(a.source, a.plan, Project(a.project))
    print(f"複製 {copied} 個檔案；parts.yaml 新增 {len(added)} 個料件（verified: false，核對後改 true）")


def build_parser():
    parser = argparse.ArgumentParser(description="CAD 專案出圖、清單與版本發布")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def command(name, fn, help_, parent=sub):
        p = parent.add_parser(name, help=help_)
        p.add_argument("--project", default=".", help="專案資料夾")
        p.set_defaults(fn=fn)
        return p

    p = command("init", cmd_init, "建立新專案")
    p.add_argument("--code", required=True)
    p.add_argument("--name", default="")
    p.add_argument("--lite", action="store_true")
    p = command("import", cmd_import, "登記 exchange/ 裡的匯出檔")
    p.add_argument("--confirm-unchanged", nargs="+", default=[], metavar="檔名")
    p = command("check", cmd_check, "檢查規則")
    p.add_argument("--json", action="store_true")
    p = command("release", cmd_release, "發布新版本")
    p.add_argument("--approved-by", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--checklist-confirmed", action="store_true")
    p = command("withdraw", cmd_withdraw, "作廢已發布版本")
    p.add_argument("release")
    p.add_argument("--by", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--parts", nargs="+", help="有錯的料號，之後必須升版")
    p = command("trial", cmd_trial, "建立試印/試切檔")
    p.add_argument("--parts", nargs="+")
    p.add_argument("--note", default="")
    command("verify", cmd_verify, "核對已發布檔案雜湊")
    command("status", cmd_status, "版本列表")
    p = command("compare-bom", cmd_compare_bom, "比對 CAD 匯出的 BOM CSV")
    p.add_argument("--csv", required=True)
    adopt_parser = sub.add_parser("adopt", help="整理舊專案")
    adopt_sub = adopt_parser.add_subparsers(dest="step", required=True)
    p = command("scan", cmd_adopt_scan, "掃描並產生計畫", adopt_sub)
    p.add_argument("--source", required=True)
    p.add_argument("--out", required=True)
    p = command("apply", cmd_adopt_apply, "依計畫複製", adopt_sub)
    p.add_argument("--source", required=True)
    p.add_argument("--plan", required=True)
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
