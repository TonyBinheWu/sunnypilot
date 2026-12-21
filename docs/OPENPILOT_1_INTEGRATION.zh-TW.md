# openpilot 1.0 整合候選版

以 carrot-wip f12fc1e 為基底，按功能移植。這份紀錄不代表行車驗收。未變更預設模型、C4 介面、Panda 韌體或 CAN 發送權限。

## 來源與執行方式

- [1.0 發布版本](https://github.com/commaai/openpilot/tree/5df3948e31e94c423a7402d06a19d7c3cf64383d) 提供 Springbok 的 AMD 圖。Scarab 的 QCOM 編譯檔取自 [mici 與 tizi 共用的 staging 版本](https://github.com/commaai/openpilot/tree/4cbaf87aa42dba546c8b9cc019bf1a6a6733d2e7/openpilot/selfdrive/modeld/models)，與 1.0 Scarab ONNX 的 checkpoint 相同。
- `openpilot/common/openpilot10_models.py` 固定每個檔案的 SHA-256 和 tinygrad 9ae5c0bd。下載僅允許待機。兩個模型各有兩種尺寸的相機轉換檔，ETCW、TW Dual、2144 與 lat2v 原路徑保留。預設值和已儲存的選擇不變。車機網頁在 comma.ai 群組列出新項目，選擇與實際執行狀態分開顯示。
- 兩個模型都需要獨立道路和廣角影像。每幀用共用記憶體傳兩張 NV12 與對齊的輸入，裝置內交替保存歷史狀態。相機尺寸、運算後端、資料型別、非有限數值與結果長度均有檢查。每次重設清除歷史。錯誤交由既有 modeld 失敗處理。
- Springbok 要求獨占裝置、供電預檢、相容橋接器及有效看門狗。保留既有整板功率預算與電壓保護。Springbok 全幅 AMD 路徑使用本分支一個模型週期的期限（50 ms），含主行程複製與回傳，首幀也適用。逾時丟棄輸出，下一對相機影格由本機處理。這不能證明實機切換必定在一幀內完成。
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

## 初版測試清單（下方另列實機進度）

1. 在安全停妥、有 Chestnut 供電與實際額定值通過檢查的 C4 上執行 Springbok，記錄冷啟動、連續延遲、功率及逾時回退。確認過期結果不發布，且本機能恢復有效訊息。
2. 在實際運行的資源配置下檢查 Scarab 的 20 Hz 相機節奏、掉幀與感知服務健康。待機量測仍有超時，不能視為通過。
3. 以同步雙鏡頭和相同校正對照 ETCW、TW Dual、2144 與 Springbok。缺少供電、原始同步資料或匹配匯出檔時，只能驗證前處理與介面。路口與停車精度仍須獨立驗證。


## C4 強制待機下的 Scarab 延遲對照

本輪 CPU 0 到 7 上線，與上方一般待機的硬體狀態不同。以同一台 C4、相同的 1344×760 緩衝配置和 600 個合成影格比較。基準採用 1f82929 的推論程式。執行 `python -m tools.dual_track.bench_scarab --frames 600 --textured`，兩版使用本輪測試工具。強制待機會讀取 P 檔觀察資料，一旦失效就停止測試。時間包含主行程輸入複製、工作行程通訊、推論及解析，輸出雜湊和訊息序列化另計。

| 版本 | P50 ms | P95 ms | P99 ms | 最大 ms | 超過 35 ms | 超過 50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 基準 | 32.623 | 37.068 | 39.909 | 45.128 | 92 | 0 |
| 優化 | 30.123 | 33.502 | 35.772 | 37.894 | 12 | 0 |
| 優化複測 | 30.112 | 33.879 | 36.791 | 42.593 | 14 | 0 |

Scarab 透過 QCOM 配置的 CPU 可見緩衝區上傳，保留一次完整複製。兩組循環狀態各自綁定經檢查的 tinygrad 輸入，重設後重新綁定。讀回先同步，再複製一份供解析器修改。Springbok 繼續走原有的 AMD 傳輸和電源檢查。

三輪均包含重設後的第 601 組訊息。按鍵名排序累計全部輸出張量位元組，SHA-256 均為 `eba345d60c2996dec6d0b05d521f2dde4c8bd891512ed1e6ee64f0fe08ab5a13`。35 ms 是外接模型的比較基準。測試沒有使用行車影像或驗證實際掉幀率。

初版 Springbok 在 C4 完成檔案驗證。獨立工作行程在啟用 AMD 前因缺少本機直供設定被攔下。以未連接運算裝置的 tinygrad 讀取 584 個權重區段和 6495 個圖節點，沒有執行 GPU 推論或寫入任何功率設定。


## Springbok 1.0 全幅 AMD 路徑

依 [comma 原始 modeld](https://github.com/commaai/openpilot/blob/5df3948e31e94c423a7402d06a19d7c3cf64383d/openpilot/selfdrive/modeld/modeld.py)，Springbok 將四組對齊的數值輸入與兩張完整 NV12 影像一次送入 AMD，在同一裝置完成相機轉換、模型推論和時序狀態交換。C4 的 1344×760 雙鏡頭每次上傳 3,244,544 位元組，含 512 位元組標頭。Scarab 沿用 QCOM 轉換和內建裝置。原本只安裝 QCOM 相機檔的車機須在待機時重新選取 Springbok，補齊兩個 big_driving_warp 檔。已驗證的模型本體可沿用。模型和相機檔的雜湊、尺寸、輸入裝置、輸出緩衝區身分皆須匹配。

本分支仍保留行程隔離、選擇器、校正檢查、供電保護和內建備援。舊版為 C4 先轉換的路徑設了 35 ms 整幀回傳期限。全幅路徑採用本分支 FRAME_SECONDS，抵達期限即丟棄，不延用上一幀。供電檢查另有自己的時限，仍包括 5 ms 取樣和上傳前等待、35 ms 完整電源檢查、50 ms 最長取樣間隔。

監控器與監督器只在背景核心 1、2、3 排程。監控器發佈雙緩衝快照，讀取端不佔用監督器的互斥鎖。故障標記改用 lstat 查核，只有確定不存在時才繼續。保護鎖會保留第一個故障原因。上傳前逾時的診斷分開記錄 USB 回傳、解鎖、查核標記、公布結果和喚醒等待者的耗時。紅字可表示模型行程已停用，即使 USB 裝置仍存在。請依當次故障紀錄確認原因。

## Springbok 與 ETCW 的 C4 供電和停車驗證

- [上游 1.0 的 modeld](https://github.com/commaai/openpilot/blob/5df3948e31e94c423a7402d06a19d7c3cf64383d/openpilot/selfdrive/modeld/modeld.py#L8-L10) 預設 GPU PPT 為 100 W。C4 的 Springbok 與 ETCW（含 lat2v-2 別名、[lat2v-3 實驗版](LAT2V_3.zh-TW.md)及三種 TW 視野）僅在直供設定檔不存在時使用這項預設。原版 ETCW / lat2v-2 在預設供電時將 GFXCLK 軟上限限制為 1300 MHz，啟動時同樣驗證 20 幀平均不超過 50 ms、單幀小於 150 ms。lat2v-3 僅使用最高 74 W 的 GPU PPT，為 FP32 啟動預留輸入功率。只設定模型程序的 GPU 上限，沒有寫入插座額定值。保留本專案的橋接板預算 105 W、5 W 取樣餘量、11.9 V 門檻、溫度與降額保護。已儲存較低設定仍優先。明確關閉、損毀設定、衝突環境、舊韌體或故障鎖都會阻擋。ETCW 專用回放採用相同保護，通用診斷仍須原有的獨立確認。須偵測到唯一且韌體符合要求的 SuperSpeed 橋接器，啟動前後均檢查供電，載入後再核對 PPT。板端數字無法證明車輛插座容量，使用前仍須核對實際線材和供電能力。
- Springbok 與 ETCW 都使用原生取樣器，由 SCons 在 larch64 建置。沿用唯一的 USB 擁有者及已核對的 usbfs 描述符，無第二次開啟。獨立單調時鐘監督 5 ms 取樣期限與 50 ms 新鮮度，避免 Python 載入權重卡住。核心 HZ=100 時，usbfs 另留一個 10 ms 刻度給系統呼叫取消，超過 5 ms 的樣本一律拒用並鎖定。開發測試以假傳輸驗證延遲、過短封包、欠壓、功率及故障旗標。故障後停止使用，檢查供電與連線，勿刪除故障鎖。
- 12 月 16 日舊版測試使用同版 QCOM 轉換檔，雙鏡頭 NV12 留在 C4，將 393,216 位元組影像及 512 位元組輸入送往 AMD。完整 Springbok 權重、循環狀態和推論保留在 eGPU。與 AMD 轉換的合成圖像對照，單位矩陣相同，另一組透視矩陣的 8 張影像每張有 9 個位元組不同，最大絕對差 191。尚無道路精度或等價性結論。
- 在 C4 更新並完成原生建置後，待機時從模型清單安裝 Springbok，舊測試版需補齊 AMD 相機檔。停妥、P 檔、強制待機觀察有效且 Chestnut 有電時，可執行 `python3 -m tools.dual_track.bench_scarab --springbok --textured --frames 600`。保持車輛靜止。測試只在記憶體建立訊息，不發布控制或變更選擇。回復可於停車時重新選擇原模型。


### 2026-12-16 舊版 QCOM 轉換路徑的實機停車結果

C4 與 Chestnut 以 5 Gbit/s 連線。雙鏡頭 1344×760 合成紋理，20 Hz，含主行程畫面複製、子行程推論與回傳，不含擷取和對外發布。每次另驗證重設後一幀，檢查有限數值、三種訊息結構以及歷史重設。未修改現用模型、插座設定或韌體。

| 模型 | 幀數 | 載入秒 | P50 ms | P95 ms | P99 ms | 最慢 ms | 超過 35 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| Springbok | 200 | 15.774 | 31.249 | 32.635 | 33.189 | 34.223 | 0 |
| Springbok | 600 | 15.784 | 31.153 | 32.732 | 33.281 | 34.633 | 0 |
| Springbok 複測 | 600 | 15.860 | 31.232 | 32.856 | 33.264 | 34.462 | 0 |
| Scarab | 600 | 4.608 | 30.079 | 33.098 | 35.140 | 39.759 | 8 |

兩次 Springbok 600 幀輸出摘要相同，SHA-256 為 `5e33ab7d8cb9c73c807fa24a3825a1bdcebc0880776a30bc690780a162a291a6`。Scarab 摘要與前版一致，未超過 50 ms。Springbok 最差餘裕僅 0.367 ms。仍須驗證持續高溫、行車服務並行、真實相機、模型精度及實際切換。