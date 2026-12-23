---
name: cad-release
description: 3D 列印與雷切工程專案的工作流：資料夾與命名規範、料件與參數、STL/STEP/DXF 檢查、BOM/列印/切割/採購清單、版本發布與作廢、試印試切、整理舊專案。不限 CAD 軟體。當使用者要建立或整理 CAD 工程專案、出清單、發布或改版、檢查列印檔或雷切檔時使用。
---

# cad-release

不綁 CAD：任何軟體匯出的 STEP、STL、DXF、PDF 都能用。建模與匯出由使用者或該 CAD 的工具完成，本 skill 負責管理、檢查與發布。

指令一律用本資料夾內的腳本，`<skill>` 是本 SKILL.md 所在資料夾：

```
python <skill>/scripts/cad_release.py <指令> --project <專案資料夾>
```

第一次使用先安裝 `pip install -r <skill>/requirements.txt`。

## 必守規則

1. **不自行補值。** 尺寸、板厚、功率、速度、重量、列印時間、授權不知道就留空或寫「待確認」，向使用者詢問。
2. **發布、作廢、豁免由使用者決定。** 只有使用者明確同意並給出姓名時才執行 `release` / `withdraw`，`--approved-by` 填使用者給的名字。
3. **`--checklist-confirmed` 只在使用者逐項確認過 `specs/release-checklist.md` 後使用。**
4. **不手動修改 `02_release/`、`01_design/exports.yaml`、舊專案來源資料夾。**
5. **檢查沒過就回報原因與修法**，不為了通過而改料件資料、刪檔或加豁免。
6. 雷切禁用材料（見 `rules/rules.yaml`）不協助產生切割檔。

## 流程

| 階段 | 做什麼 | 指令 / 文件 |
|---|---|---|
| 1 建案 | 建資料夾；改 `project.yaml` 的機台範圍 | `init --code RBT [--lite]` |
| 1' 整理舊案 | 掃描、給使用者看計畫、確認後複製 | `adopt scan` / `adopt apply`，見 `specs/adopt.md` |
| 2 需求 | 填 `00_docs/requirements.md`、`params.yaml`，使用者確認後才建模 | `specs/parameters.md` |
| 3 建模 | 用使用者的 CAD（Inventor 可用 `inventor-cad` skill）；登記料件到 `parts.yaml` | `specs/folder-and-naming.md` |
| 4 匯入 | 匯出檔放 `01_design/exchange/`，檔名 `<料號>_<名稱>.<副檔名>` | `import` |
| 5 檢查 | 逐條回報錯誤與修法 | `check` |
| 6 試作 | 試印、試切；結果寫回參數 | `trial --parts ... --note ...` |
| 7 發布 | 走檢查清單，取得使用者確認 | `release --approved-by ... --reason ... --checklist-confirmed` |
| 7' 版控 | 提交、打 tag（使用者要求推送時才推送） | `git add -A`、`git commit`、`git tag R01` |
| 8 變更 | 升版次或給新料號，重新匯出、匯入、發布 | `specs/versioning-release.md` |

其他指令：`status`、`verify`（核對舊版沒被改動）、`withdraw R02 --by ... --reason ... [--parts ...]`、`compare-bom --csv bom.csv`。

製作完成的數量記在 `04_production/made.csv`（欄位 `id,rev,qty,date,note`），下一版的重印重切清單會扣掉。

## 目前不支援

- 自動從 CAD 匯出、把參數寫回 CAD。
- 自動產生或標註工程圖。工程圖由使用者在 CAD 出 PDF；腳本只檢查有沒有缺、紙張大小，**尺寸與圖框內容需人工看**。
- 3MF、SVG 只收檔不檢查內容。
- 組裝說明書不在本 skill；Inventor 組立可用 `inventor-assembly-instructions`，PDF 放 `01_design/exchange/manual/` 會一併收進發布版。

## 文件

- `specs/folder-and-naming.md`：資料夾、料號、`parts.yaml` 欄位
- `specs/outputs.md`：各種產出的格式
- `specs/parameters.md`：設計參數與製程參數
- `specs/versioning-release.md`：版次、發布、作廢
- `specs/adopt.md`：整理舊專案
- `specs/release-checklist.md`：發布前人工確認
