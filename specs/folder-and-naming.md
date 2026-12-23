# 資料夾與命名

## 資料夾

```
<專案>/
├─ project.yaml      專案代碼、機台範圍
├─ parts.yaml        料件清單（料號、版次、數量的唯一來源）
├─ params.yaml       設計參數
├─ profiles/         列印與雷切製程參數
├─ 00_docs/          需求、介面尺寸
├─ 01_design/
│  ├─ native/<軟體>/ 原始檔（Inventor 的 .ipj 放這裡）
│  ├─ vendor/        外購與下載模型
│  ├─ exchange/      匯出檔入口；manual/ 放組裝說明 PDF
│  └─ exports.yaml   import 指令維護
├─ 02_release/
│  ├─ R02/           最新版
│  └─ _archive/R01/  舊版
├─ 03_trial/         試印、試切（DRAFT）
├─ 04_production/    made.csv、排版檔、紀錄
└─ CHANGELOG.md
```

精簡模式（`init --lite`）只建 `project.yaml`、`parts.yaml`、`params.yaml`、`CHANGELOG.md`、`01_design/exchange/`、`02_release/`，其他用到再建。

最上層出現其他資料夾會警告。

## 料號

`<專案代碼>-<類別>-<三位流水號>`，例如 `RBT-P-001`。

| 類別 | 意義 | 發布必備 | 可附帶 |
|---|---|---|---|
| A | 組立 | 無 | STEP、圖面 |
| P | 列印 | STL、STEP | 3MF、圖面 |
| L | 雷切 | DXF | SVG、STEP、圖面 |
| B | 外購 | 無 | 無 |

- 超過加工範圍而分件：`RBT-P-005-1`、`RBT-P-005-2`，接合方式寫 `join`。
- 鏡像件給獨立料號。款式寫 `variant` 欄，不編進料號。
- 料號用過就不重複使用。
- 名稱不含空格與 `\ / : * ? " < > |`，可用中文。
- **原始檔名不含版次**。版本字樣（`v2`、`final`、`最終版`）會警告。

## 匯出檔名

放進 `01_design/exchange/`：`<料號>_<名稱>.<副檔名>`（只有料號也可以）。同一料件同一種類只能有一個檔。發布時自動改成 `<料號>_<版次>_<名稱>.<副檔名>`。

## parts.yaml 欄位

| 欄位 | 必填 | 說明 |
|---|---|---|
| `id` `name` `category` `rev` `qty` | 是 | `rev` 加引號；`qty` 是每套數量 |
| `material` | P、L | |
| `thickness_mm` | L | 實測板厚 |
| `profile` | 建議 | `profiles/<名稱>.yaml` |
| `source` | 建議 | 相對 `01_design/` 的原始檔，或雲端文件網址 |
| `source_version` | 雲端 CAD | 改模型後要更新，才能偵測舊匯出檔 |
| `params` | | 用到的設計參數名稱 |
| `drawing_required` | | `true` 時發布必須有 PDF 圖面 |
| `expected_size_mm` | | `[x, y, z]`，核對 STL 單位與尺寸，建議填 |
| `compatible_revs` | | 已做好的哪些舊版次仍可沿用 |
| `color` `orientation` `supports` `notes` `join` | | 進列印清單 |
| `slicer: {minutes:, grams:}` | | 只填切片軟體的實際結果 |
| `spec` `supplier` `link` `price` | B | 進採購清單 |
| `origin` `license` `origin_url` | 下載模型 | `origin: downloaded` 時後兩項必填 |
| `status: obsolete` | | 停用料件 |
| `verified: false` | | 整理舊案帶入，核對後改 `true` |
| `waivers: {代碼: 原因}` | | 豁免某項錯誤，會記入發布紀錄 |

豁免需使用者同意。料號、版次、版次未升、禁用材料、已作廢版次、檔案損毀等不可豁免。
