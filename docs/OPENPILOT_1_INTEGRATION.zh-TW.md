# openpilot 1.0 整合候選版

以 carrot-wip f12fc1e 為基底，按功能移植。這份紀錄不代表行車驗收。未變更預設模型、C4 介面、Panda 韌體或 CAN 發送權限。

## 來源與執行方式

- [1.0 發布版本](https://github.com/commaai/openpilot/tree/5df3948e31e94c423a7402d06a19d7c3cf64383d) 提供 Springbok 的 AMD 圖與相機轉換。Scarab 的 QCOM 編譯檔取自 [mici 與 tizi 共用的 staging 版本](https://github.com/commaai/openpilot/tree/4cbaf87aa42dba546c8b9cc019bf1a6a6733d2e7/openpilot/selfdrive/modeld/models)，與 1.0 Scarab ONNX 的 checkpoint 相同。
- `openpilot/common/openpilot10_models.py` 固定每個檔案的 SHA-256 和 tinygrad 9ae5c0bd。下載僅允許待機。兩個模型各有兩種尺寸的相機轉換檔，ETCW、TW Dual、2144 與 lat2v 原路徑保留。預設值和已儲存的選擇不變。車機網頁在 comma.ai 群組列出新項目，選擇與實際執行狀態分開顯示。
- 兩個模型都需要獨立道路和廣角影像。每幀用共用記憶體傳兩張 NV12 與對齊的輸入，裝置內交替保存歷史狀態。相機尺寸、運算後端、資料型別、非有限數值與結果長度均有檢查。每次重設清除歷史。錯誤交由既有 modeld 失敗處理。
- Springbok 要求獨占裝置、已確認供電、相容橋接器及有效看門狗。保留既有整板功率預算與電壓保護。推論含主行程複製與回傳限時 35 ms，首幀也適用。逾時丟棄輸出，下一對相機影格由本機處理。這不能證明實機切換必定在一幀內完成。
- 保留 Carrot 的停車計畫、較低的 MPC 目標、額外跟車距離和個人化設定。新模型加入 1.0 低速停車判定。Carrot 的 Autospeed 接收原有 forceDecel 訊號。常時睡意警示只在有效視覺監測、行駛檔且無更高優先的注意力警示時累積，採 10 秒、60 秒冷卻及每次執行最多 3 次。事件編號 106 已由 audio3 使用，故附加 135。保留原有 DM2 接管與鎖定策略。
- 沿用 Carrot 的 radarcan 與 radard_dpath、車款識別及 HDA2 線束設定。測試涵蓋 CAN 批次、雷達時間和側向位置。AGNOS 20.8 映像清單與 1.0 的 Git blob 相同，無需刷寫。沿用現行 CPU 排程和啟動流程。

## 可重現驗證

在已備妥原生相依套件的開發環境執行 `python -m pytest -o addopts='' openpilot/selfdrive/modeld/tests/test_openpilot10.py openpilot/selfdrive/modeld/tests/test_sunny_startup.py openpilot/selfdrive/monitoring/test_sleep_warning.py`。若指定 `OPENPILOT10_FIXTURES`，目錄須含 scarab.pkl、springbok.pkl、warp1344.pkl、warp1928.pkl、big_warp1344.pkl、big_warp1928.pkl 與 tg.zip。檔案依清單驗證，只讀取模型的結構與輸出切片。權重和原始影像均不進 Git。

待機且模型已裝入隔離儲存區時，`python -m tools.dual_track.bench_scarab` 執行本機合成輸入。測試只在記憶體組裝訊息，不發布 IPC。工作目錄、PYTHONPATH 和 CARROT_BIG_MODEL_DIR 必須指向同一候選版及其測試模型。測試期間維持待機，勿在行車中執行。

| C4 合成雙鏡頭輸入 | 幀數 | P50 | P95 | P99 | 最大值 | 超過 50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1344×760 | 600 | 41.494 | 48.944 | 52.929 | 58.930 | 23 |
| 1928×1208 | 100 | 46.211 | 54.222 | 56.355 | 59.073 | 22 |

單位為毫秒。量測包含傳送影格、推論、解碼和工作行程回傳。未包含相機擷取及發布。600 幀另加重設後一幀，601 組 modelV2、drivingModelData、cameraOdometry 均可建立。待機僅 CPU 0 到 3 上線，未改動核心或時脈。第二列只測影像尺寸，沒有使用 C3X 實機。

## 合併前仍需驗證

1. 在安全停妥、有 Chestnut 供電與實際額定值通過檢查的 C4 上執行 Springbok，記錄冷啟動、連續延遲、功率及逾時回退。確認過期結果不發布，且本機能恢復有效訊息。
2. 在實際運行的資源配置下檢查 Scarab 的 20 Hz 相機節奏、掉幀與感知服務健康。待機量測仍有超時，不能視為通過。
3. 以同步雙鏡頭和相同校正對照 ETCW、TW Dual、2144 與 Springbok。缺少供電、原始同步資料或匹配匯出檔時，只能驗證前處理與介面。路口與停車精度仍須獨立驗證。
