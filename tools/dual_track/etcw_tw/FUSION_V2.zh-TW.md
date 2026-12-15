# ETCW Driving Full View TW Dual · Fusion TW v2

[下載桌機離線回放包](https://github.com/TonyBinheWu/sunnypilot/releases/download/fusion-tw-v2-replay.1/Fusion-TW-v2-replay.zip)

此版本提供 Cheddar 和 Kronos 蒸餾出的 512 個縱向係數、推論程式與彙總結果。適用於桌機離線評估。未通過實車驗收，沒有連接車輛控制、修改車機設定或加入行車模型選單。C4 停車測的是教師模型 Kronos，RX 9060 尚未驗證此候選模型。

## 先跑一次推論

解壓縮後在該資料夾開啟終端機。建議使用 64 位元 Python 3.12 獨立環境。下列指令使用 CPU。

```bash
python -m pip install "numpy>=2.2,<3" onnx==1.20.1 onnxruntime==1.23.2
python fusion_tw_v2.py
```

首次執行從 [sunnypilot 模型庫](https://huggingface.co/datasets/sunnypilot/sunnypilot_models_v1/tree/e0530d6d123cee62fa08775c698620ba8a72acc3/models/onnx) 下載約 734 MiB 的 ETCW Driving (November 21, 2026)。已有相同檔案可指定 `--base /path/to/big_driving_supercombo.onnx`。每次檢核底模、係數和組合後模型的 SHA-256，僅在記憶體組合。測試成功會印出 `"inference_ok": true`。單幀合成影像只檢查推論能否運作，不提供駕駛評分。

## 回放自己的雙鏡頭片段

在已建置的 carrot-wip 桌機開發環境執行第一行。使用經授權的 Training Studio 完整台灣行程片段目錄，包含 complete.json、rlog.zst、fcamera.hevc 和 ecamera.hevc。範例以 500 為第一個評分影格索引，必須有連續 132 個暖機影格及 40 個評分影格。請選擇校正與相機時間戳均有效的區間。匯出檔含道路影像，請留在本機。

```bash
python -m tools.dual_track.etcw_tw.fusion_window /path/to/segment 500 /path/to/window.npy
```

回到下載包目錄，將 0.875 換成上一步印出的實際時間。輸出含 40 筆縱向加速度預測，單位為 m/s²。使用 CUDA 的桌機可在另一環境安裝 onnxruntime-gpu 1.23.2 取代 CPU 套件並加入 `--cuda`。

```bash
python fusion_tw_v2.py --frames /path/to/window.npy --horizon 0.875
```

## 結果如何判讀

8 段留出紀錄中有 5 段誤差下降，平均絕對誤差由 0.4724 降到 0.4441 m/s²。路口和機車穿插的最大誤差分別由 0.9909、1.0354 增至 1.0099、1.0961 m/s²。此版本保留 Dual 的兩路 512 × 256 取樣，沒有原生雷達輸入。教師模型在這批紀錄中遮掉雷達後預測未變。詳見 [實驗紀錄](https://github.com/TonyBinheWu/sunnypilot/blob/fusion-tw-v2-replay.1/tools/dual_track/etcw_tw/FUSION.zh-TW.md)。
