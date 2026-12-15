# ETCW Dual 與 Impala 的離線蒸餾

此實驗只調整 ETCW Dual 最後輸出層的縱向加速度權重，未改動原版權重、車機目錄、轉向、跟車控制或雷達輸入。使用 [sunnypilot 模型庫固定版本](https://huggingface.co/datasets/sunnypilot/sunnypilot_models_v1/tree/e0530d6d123cee62fa08775c698620ba8a72acc3/models/onnx) 的 ETCW Driving 與 Impala Model。兩個 ONNX 檔的輸入、狀態和輸出切片相同，但決策層結構不同，無法直接逐層平均。

## 方法與判讀

- 兩模型各自保留完整的歷史狀態。學生使用 Dual 的雙鏡頭邊緣擴展，教師使用原始視角。兩者的每路影像都是 512×256。兩者均沒有原生 352 列或雷達欄位。
- 台灣 EV6 已檢視片段按行程隔離。開發組 6 段，驗證組 8 段，每段暖機 132 幀後評分 40 幀。重用先前的片段，未新增獨立行程。依車輛延遲以 0.875 秒後的實際加速度對齊，排除縱向介入或資料缺失的評分窗，無方向請求，未重現閉環控制。
- 開發組 240 幀中有 118 幀教師較接近觀測值。只在這些幀將師生差異限制在正負 0.4 m/s² 後取一半作為學習目標，其他幀的修正目標為零。以嶺迴歸更新 512 個 FP16 係數，量化前的更新向量長度限制在原列長度的四分之一。這些是訓練限制，不能當作實際輸出保證。
- 在桌機 RTX 2080 Ti 以 ONNX Runtime CUDA 重新載入改過的模型回放驗證組。除縱向加速度一個值以外，逐幀比對輸出向量其餘部分的雜湊，8 段全部相符。未執行 C3X、C4 或 RX 9060 實機驗證。

| 驗證情境 | Dual | Impala | 蒸餾後 Dual | 誤差下降的片段 |
| --- | ---: | ---: | ---: | ---: |
| 路口 | 0.30358 | 0.31298 | 0.28735 | 1/2 |
| 機車 | 0.38281 | 0.25388 | 0.33803 | 2/3 |
| 對向來車 | 0.67454 | 0.59365 | 0.64132 | 2/3 |
| 整體 | 0.47240 | 0.39607 | 0.43909 | 5/8 |

表中為加速度平均絕對誤差（m/s²）。蒸餾後整體下降約 7.1%，仍高於 Impala。機車組也高於[相同驗證組的原版 ETCW](USAGE.zh-TW.md) 的 0.28530。相鄰影格加速度平均變化由 0.06339 降至 0.06311 m/s²。未驗證實際舒適性、轉向時機或避障成功率。

## 雷達資料可用性

14 段的 CarParams 皆為 radarUnavailable=true。11 段含 D 檔且車速介於 0 至 10 km/h 的資料，取前 100 ms 內最近一筆有效車況。共 6,103 筆有效 liveTracks，含目標的筆數為零。不能把空清單解讀為淨空。此檢查沒有解碼原車所有 CAN 訊息。

[上游 PR #2144](https://github.com/sunnypilot/sunnypilot/pull/2144) 的 162 欄位輸入最多保留 32 筆縱向距離大於零且小於 150 m、橫向絕對值小於 15 m 的目標。車後與未被追蹤的障礙物沒有覆蓋保證。狹窄空間需另驗證靜止障礙物、車身掃掠範圍、各感測器涵蓋區與資料失效處理。

## 桌機重現

使用本機既有標註與已授權的同步行程。依賴同一工作區的 paired.py 和 scenes.py 車輛延遲對齊版本。輸出目錄須為新目錄。工具只留存一列離線權重與匿名彙總表，請存於受保護且不納入版本控制的資料夾。

```sh
python -m tools.dual_track.etcw_tw.distill --dataset "$DATASETS" --panel .analysis/etcw-scenes/panel.json \
  --model "$ETCW_MODEL" --onnx "$ETCW_ONNX" --teacher "$IMPALA" --output .analysis/etcw-scenes/dual-impala-run
python -m tools.dual_track.etcw_tw.radar_coverage "$DATASETS" .analysis/etcw-scenes/panel.json
```
