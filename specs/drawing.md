# 畫圖與輸出

## 模型檔

```python
import cadquery as cq

def build(p):                      # p = 介面與參數.yaml 的「參數」
    finger = cq.Workplane("XY").box(10, p["指爪長"], 6)
    plate = cq.Workplane("XY").rect(80, 50).extrude(p["板厚_壓克力"])
    return {"指爪": finger, "面板": plate}
    # 雷切要雕刻：{"面板": {"solid": plate, "engrave": 線, "score": 線}}
```

- 鍵名要和 `零件.yaml` 的零件名一致。
- 模型檔放 `模型/<機構>/`；共用函式放 `模型/` 內，用一般 `import`。
- 只執行 `零件.yaml` 指名的模型檔與 `整機.py`。模型檔是會執行的程式，不要指向來路不明的檔案。

`整機.py`（選用）：`def build(parts, p)` 回傳 `cq.Assembly`，`parts` 是有模型的零件形狀。

## 輸出規定

| 製程 | 輸出 | 出版時檢查 |
|---|---|---|
| 列印 | STL、STEP（mm） | 網格封閉、單位、列印範圍 |
| 雷切 | DXF（mm，1:1，CUT/ENGRAVE/SCORE）、STEP | 等厚平板、輪廓封閉、無重複線、雷切範圍、禁用材料 |
| 加工 | STEP | 單位 |
| 外購 | 無 | |
| 工程圖 | PDF，A3/A4，第三角法 | 有沒有、是否更新。尺寸與圖框需人工看 |

圖框欄位：零件名、版號、材料、比例、單位、日期。
