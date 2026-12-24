# cad-release

3D 列印與雷切專案：**畫圖 → 出版（完整檔案＋清單）→ 製作 → 改版**。

## 安裝

需要 Python 3.10 以上。

```
git clone https://github.com/c-yuren/cad-project.git ~/.claude/skills/cad-release
pip install -r ~/.claude/skills/cad-release/requirements.txt
```

在 Claude Code 說「用 cad-release 開一個新專案，做 ……」。

## 範例

`examples/demo/`：出版過 V1.0 與 V1.1 的小專案（數值僅供示範）。

## 測試

```
python -m unittest discover -s tests -v
```

未安裝 CadQuery 時，相關測試會略過。

流程見 `SKILL.md`，規則見 `specs/` 與 `rules/rules.yaml`。
