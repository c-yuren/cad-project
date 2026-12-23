# 整理舊專案

```
cad_release.py init --project <新專案> --code RBT
cad_release.py adopt scan  --project <新專案> --source <舊資料夾> --out <計畫資料夾>
  （編輯 adopt_plan.csv）
cad_release.py adopt apply --project <新專案> --source <舊資料夾> --plan <計畫資料夾>/adopt_plan.csv
```

- 舊資料夾只讀，不移動、不改名、不刪除。
- 所有檔案（暫存與備份除外）按原結構複製到 `01_design/native/legacy/`，避免組立參照斷掉。
- STL、STEP、DXF 等另外複製一份到 `exchange/` 並配料號，原生檔保留原檔名。
- 同一名稱的多個版本取修改時間最新者，**修改時間不一定代表最新版**，請使用者確認。
- 類別是從副檔名猜的，請核對。

## 計畫欄位

`action`（`copy` / `skip`）、`type`、`old_path`、`new_path`、`part_id`、`name`、`note`。
可改 `action`、`new_path`、`part_id`、`name`；刪掉 `part_id` 就不建料件。

## 套用後

新料件是 `verified: false`、版次 `A`、數量 `1`、材料空白。逐一核對後改 `true`，才能發布。
接著執行 `import` 與 `check`。
找不到原始檔的 STL 無法證明對應哪個版本，由使用者判斷是否採用。
請用 CAD 開啟 `native/legacy/` 裡的組立，確認參照正常。用絕對路徑的參照仍會指向舊資料夾。
