# ETCW Driving Full View TW 離線對照

2026-12-15 的台灣紀錄顯示，擴大邊緣取樣會改變跟車與加減速預測。**保留原版 ETCW 作為車機版本**。實驗只輸出彙總差異，沒有寫入模型選單、行車服務、參數或控制指令。

## 方法

* 固定車機大模型 `sunny-28-24-b42fec8f40`。原始 AMD 檔和 [sunnypilot ONNX 檔](https://huggingface.co/datasets/sunnypilot/sunnypilot_models_v1/tree/e0530d6d123cee62fa08775c698620ba8a72acc3/models/onnx/ETCW%20Driving%20%28November%2021%2C%202026%29) 各自驗證 SHA-256，並核對訓練檢查點、輸出欄位和張量尺寸。沒有重新訓練或改寫權重。
* 基準組使用原本 512×256 的投影幾何。實驗組在同一尺寸保留中央 x=128–383、y=32–175 的像素，向外以二次曲線逐步增加取樣距離，受各鏡頭校正後的可用邊界限制。遠角和廣角仍合成 uint8 的 (2,6,128,256)。無須新增 FIDX、速限或雷達輸入。與 [352 列原生全視野研究](../FULL_VIEW.zh-TW.md) 分開。
* `--edge-fraction` 控制邊緣取樣位移。0 是相同輸入對照，0.25 是四分之一位移，1 是完整位移。此值不代表視角增幅。擴大覆蓋也會降低外圍取樣密度。
* 同一段使用相同校正、同一影格 ID 且兩鏡頭 EOF 差在 10 ms 內。挑最長連續片段的中央視窗，要求兩路影片索引及影格 ID 連續，間距 30–70 ms。兩組影像、意圖及特徵歷史各自維護，每段清零。固定無換道請求、靠右行駛及兩個 0.3 秒的 action_t，僅比較取樣差異。這些條件沒有重建每位車主的實際輸入。
* 沿用已授權資料的完整性、台灣定位和校正篩選。每趟按目錄排序取第一個合格片段。247 段雙鏡頭檔均為 C4 尺寸。抽出 5 趟各一段，共 5,984 組合格候選，另有一段未通過。每段 132 組歷史暖機、32 組評分，共 820 組輸入、160 組評分。最大同步差 70.987 微秒。評分片段包含靜止、低速轉向與最高約 73 km/h 的行駛。

## 對照結果

桌機 RTX 2080 Ti 使用 ONNX Runtime 1.23.2 CUDA 執行兩組 ETCW 推論。相同參考輸入連續 10 次，四項差異均為零。桌機與 AMD 編譯檔內存的單筆參考輸出存在數值差異，兩個 action 分量的絕對差各約 0.00049、0.00195，尚未在 RX 9060 上回放。

| 相對原版的絕對差異 | 四分之一位移平均 | 四分之一位移 P95 | 完整位移平均 | 完整位移 P95 |
|---|---:|---:|---:|---:|
| 橫向加速度預測（m/s²） | 0.019 | 0.049 | 0.029 | 0.074 |
| 縱向加速度預測（m/s²） | 0.193 | 0.469 | 0.172 | 0.359 |
| 33 個規劃點的橫向位置平均差（m） | 0.045 | 0.133 | 0.088 | 0.309 |
| 三個前車機率輸出的平均差（百分點） | 2.00 | 10.85 | 7.86 | 44.55 |

完整位移下，單幀三個前車機率的平均差最大達 52.65 個百分點。四分之一位移可縮小前車機率差異，但縱向加速度差異反而增加。沒有道路真值或車輛閉環回饋，不能由差異判斷哪一組更準。這批樣本只涵蓋 8 秒的評分影像，不能外推行車安全性。

完整位移下，遠角與廣角的水平來源像素跨度分別為基準的 1.957、2.438 倍，四分之一位移為 1.239、1.359 倍。此處比較來源座標的最大值與最小值所涵蓋的範圍。兩種位移的中央索引都保持一致，這批 C4 影像未出現超界取樣。另以 tinygrad CUDA 和 NumPy 比對完整位移的 820 組輸入，像素完全一致。

## 重現方式

使用專案 Python 3.12 環境、ffmpeg、ffprobe、pycapnp、zstandard、NumPy 和 tinygrad。將現有資料目錄、原始車機模型及相符 ONNX 路徑分別指定給 DATASETS、ETCW_MODEL 和 ETCW_ONNX。原始檔與行程資料留在本機。

```sh
export PYTHONPATH=.:opendbc_repo:tinygrad_repo
python -m tools.dual_track.etcw_tw.full_view "$DATASETS" --model "$ETCW_MODEL" --device CUDA
for s in 1 0.25; do
  python -m tools.dual_track.etcw_tw.full_view "$DATASETS" --model "$ETCW_MODEL" --onnx "$ETCW_ONNX" --edge-fraction "$s"
done
FULL_VIEW_CROSS=1 FULL_VIEW_CUDA=1 python -m pytest --noconftest -o addopts='' -q tools/dual_track/test_full_view.py tools/dual_track/etcw_tw
```

* C3X 1928×1208 和 C4 1344×760 均支援連續 NV12 和對齊列距。可在停駛裝置用 `--device QCOM` 比對取樣，或在合格 Chestnut 平台用 `--device AMD`。這兩個命令只處理影像。Adreno 630 和 gfx1200 取樣核心已交叉編譯。C3X 僅用合成畫面測試，未實機驗證。
* 加入 `--onnx` 時採用 NumPy 取樣，讓 ONNX Runtime 獨占 CUDA 上下文。不要同時指定 tinygrad CUDA 取樣。交叉編譯測試需 LLVM 20 和 tinymesa 25.2.7.2。若未提供權重路徑，依賴權重的測試會略過。
* 在已安裝 ETCW 指定 tinygrad 執行環境的停駛 C4 或合格台架，以 `--infer-rx9060` 取代 `--onnx "$ETCW_ONNX"` 可執行原始 AMD 雙組回放。保留既有硬體限制、供電檢查與獨占鎖，沒有開放 C3X 直接啟用外接 AMD。RX 9060 需另量 USB 傳輸、延遲、溫度、功耗和掉幀。桌機結果無法代表這些數據。
