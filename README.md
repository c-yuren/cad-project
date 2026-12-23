# cad-release

3D 列印與雷切工程專案的工作流，不限 CAD 軟體。本 repo 是工具與專案範本；實際專案建議各自一個 repo。

## 安裝

需要 Python 3.10 以上。

```
git clone https://github.com/c-yuren/cad-project.git ~/.claude/skills/cad-release
pip install -r ~/.claude/skills/cad-release/requirements.txt
```

之後在 Claude Code 說「用 cad-release 建一個新專案」。也可以直接用指令。

## 快速開始

```
python scripts/cad_release.py init --project ../rbt --code RBT --name 機器手臂
# 編輯 ../rbt/parts.yaml，匯出檔放 ../rbt/01_design/exchange/
python scripts/cad_release.py import  --project ../rbt
python scripts/cad_release.py check   --project ../rbt
python scripts/cad_release.py release --project ../rbt --approved-by 姓名 --reason 首版 --checklist-confirmed
```

`examples/demo/` 是發布過一版的範例專案（數值僅供示範，不是可製作的設計）。

## 測試

```
python -m unittest discover -s tests -v
```

## 文件

流程見 `SKILL.md`，規範見 `specs/`，腳本讀取的規則在 `rules/rules.yaml`。
