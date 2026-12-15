# 雙鏡頭全視野離線回放

本工具在開發電腦上讀取 Training Studio 已授權的本機片段，只輸出彙總計數。它沒有註冊到 manager、車機模型選單或控制流程。請保留原有模型和校正，不要將 352 列取樣直接塞入 256 列模型。

取樣幾何參考 [sunnypilot #2144 的固定版本](https://github.com/sunnypilot/sunnypilot/blob/64ad29ff7553d3da960f3c0e252efb391874e2cd/openpilot/sunnypilot/modeld_v2/foveation.py)。授權說明見 [modeld_v2/LICENSE.md](../../openpilot/sunnypilot/modeld_v2/LICENSE.md)。

This project uses software from Haibin Wen and SUNNYPILOT LLC and is licensed under a custom license requiring permission for use.

## 回放

使用 Python 3.12、NumPy、pycapnp、zstandard、ffprobe 和 ffmpeg。GPU 路徑使用本分支 tinygrad。從專案根目錄執行下列指令，環境變數指向本機私有檔案。

```sh
export PYTHONPATH=.:opendbc_repo:tinygrad_repo
python -m tools.dual_track.full_view "$DATASETS" --device NP --samples 8
python -m tools.dual_track.full_view "$DATASETS" --device CUDA --samples 32 --per-route 1 \
  --radar-log "$EV9_RLOG" --radar-log "$SORENTO_RLOG"
```

* 每段須有 complete.json、rlog.zst、fcamera.hevc 和 ecamera.hevc。核對收集政策、授權版本、三個檔案大小及 SHA-256。只選取有有效定位落在台灣本島附近經緯度範圍的片段。每趟預設取第一個合格片段，依同步索引等距取樣。可用 `--per-route 0` 遍歷所有片段。
* 使用同一 frameId、兩路 EOF 差距不超過 10 ms 的影像。用較早的 EOF 檢查已校正的 liveCalibration，期限 500 ms。採原始 rpyCalib，不套用個人偏航微調。影片序號不連續就停止，禁止補造缺失影像。
* 遠角在前，廣角在後。C4 採 1344×760，C3X 採 1928×1208。以實際影像尺寸選擇幾何，兩路必須一致。支援緊密 NV12 及 VisionIPC 的對齊列距。主機先依校正建立取樣表，tinygrad 依表擷取四個亮度平面和 U、V。輸出為 uint8 的 (2, 6, 176, 256)。每組 GPU 結果均與 NumPy 同表對照，無法據此驗證模型或道路真值。
* `--model` 可檢查原生 SPTGPLN1 檔的輸入宣告。要求 view=foveated 與相容的影像及歷史尺寸，不執行權重。省略時使用參考格式，報表會標為 reference。FIDX 僅供宣告此欄位的模型，1 至 6 秒，預設 3。速限採有效 navInstruction，期限 1.5 秒，單位 m/s。liveTracks 期限 150 ms，排除雷達錯誤，依距離選最近的 32 個前方目標。沒有可用資料就填未知。另給的雷達檔只單獨統計。
* `--device QCOM` 和 `--device AMD` 供後續離線台架驗證。車機須處於停駛狀態。AMD 須有經確認的 Chestnut USB gfx1200、獨占鎖及合格電源設定。現有硬體政策會拒絕 C3X 直接啟動外接 AMD，仍可在合格的外接測試平台回放 C3X 尺寸。沒有自動重啟、安裝或切換模型。

## 2026-12-15 離線結果

取自 5 趟 C4 台灣行車紀錄，各 1 段，合計有 5,984 組同步且校正有效的候選。每段抽 32 組，共 160 組。另有 1 段未符合篩選條件。桌機 RTX 2080 Ti 與 NumPy 結果逐位元組相同，抽樣最大 EOF 差為 73.383 微秒。

| 指標 | 遠角 | 廣角 |
| --- | ---: | ---: |
| 不重複亮度來源像素數相對標準取樣的平均比值 | 1.3105 | 1.5257 |
| 投影超出影像邊界而限制在邊緣的比例 | 5.85% | 3.72% |

比值計算每個畫面四個 Y 平面所用的不同來源位址數，再除以標準 512×256 的數量。這項指標不等於視角增幅、辨識率或道路表現。抽樣影像未有可用的原始雷達目標與有效速限。獨立的 EV9 雷達回放有 998 / 1,200 筆訊息含可用目標，Sorento 有 1,200 / 1,200 筆，分別封裝 998 與 19,222 筆目標觀測。重複出現的同一台車會被多次計入。

兩個尺寸均以合成 NV12 驗證緊密及對齊格式，並使用 LLVM 20 及 tinymesa 25.2.7.2 將取樣核心交叉編譯為 gfx1200 及 Adreno 630 IR3。具備相依套件的開發機可執行以下測試。

```sh
FULL_VIEW_CROSS=1 FULL_VIEW_CUDA=1 python -m pytest --noconftest -o addopts='' -q tools/dual_track/test_full_view.py
```

尚缺 C3X 實拍雙鏡頭、配對的實際雷達與速限，以及接受完整輸入格式的駕駛權重。現有 N16 樣本的 new_img 和 state_img_q 高度均為 128。後續需另外驗證原生模型推論、實機雙鏡頭投影、USB 傳輸、延遲、功耗和掉幀。這份報告不作為啟用實車控制的依據。
