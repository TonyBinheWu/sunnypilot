# lat2v-3 實驗版 · AMD gfx1200

僅供開發與封閉場地評估。已在開發機上用 RDNA 4 指令模擬器執行 AMD 機器碼。尚未量測實體 gfx1200 的延遲、持續功耗、熱穩定性或駕駛表現。不得把模擬通過當成道路驗收。

## C4 傳輸與供電

C4 沿用 100 W 預設供電設定。lat2v-3 的 FP32 圖從第一次提交即使用較低的 GPU PPT 上限 74 W，並遵守更低的既有上限。另在驅動支援的範圍內將 GFXCLK 軟上限降至最多 1000 MHz，以減少短時間升頻。PPT 與橋接器輸入功率分別檢查。實際電壓、電流、故障鎖、溫度或時限不符合要求時仍停止推論。

相容的模型直接把兩個 NV12 平面組寫入共享封包。必須確認排列、邊界、張量位址一致，否則沿用原傳輸方式。這會減少主機複製，不改 USB 線速、像素、模型權重或驗證門檻。

## 選用及復原

1. 使用含此項目的 carrot-wip 版本。停車並進入離線狀態，在模型選擇器的外接模型清單選擇 **lat2v-3 (gfx1200, Experimental)**。下載無須先連接 GPU。
2. 下載器檢查套件長度及 SHA-256，另核對兩種相機轉換檔及固定版執行環境。僅完整下載成功後儲存選擇。下次開機套用，沒有自動切換或取代舊模型。實際推論需要支援的 C4、Chestnut USB AMD gfx1200 和合格供電。
3. 新模型啟動時先對照四組輸出，再測試整合後的相機流程。20 幀平均不得超過 50 ms，任一幀必須小於 150 ms。若自測、供電或速度檢查失敗，請保持停車並查看錯誤。可從同一清單重新選用 lat2v-2 並重開機。不得清除故障鎖來強制執行。

## 模型及限制

以 ETCW Driving 為底，沿用 R3 的縱向係數與 Alpamayo 2 Edge 教師訓練結果。權重以 FP16 儲存，主要運算升為 FP32。精度轉換可能影響所有輸出和運算成本。未新增自動號誌通行、行人優先權判定、碰撞避讓或停車控制。選擇器使用獨立模型 ID，不會冒用 lat2v-2 的控制器特例。沒有新增 CAN 權限或改動 Panda。

[下載實驗版和驗證摘要](https://github.com/TonyBinheWu/sunnypilot/releases/tag/lat2v-3-gfx1200-r1) · [供電條件](OPENPILOT_1_INTEGRATION.zh-TW.md) · [精度重現](../tools/dual_track/etcw_tw/README.zh-TW.md)

- 檔名為 lat2v-3-gfx1200.pkl，798,321,283 位元組，SPTGPLN1 格式。限用專案內的讀取器與固定版 tinygrad，請勿用一般 pickle 載入。
- SHA-256 為 2336818213d513204a8f3389b6fa7f405fc2f8fca97835f73529bf95c881af0e。
- 共 478 次核心呼叫，75 個不同程式。編譯目標為 amdgcn-amd-amdhsa gfx1200，編譯器為 Clang 19.1.7。原始七組自測輸入由固定種子 7 產生。自測採用本版本 CUDA 參考及原始相對、絕對各 0.001 容差。沒有在套件附加訓練影像或行車紀錄。
- 僅採用在開發機離線完成的驗證。模型下載與車機載入是不同步驟，使用前仍須通過本機硬體檢查。完整授權與來源聲明隨發行附件提供。

This software is licensed under a custom license requiring permission for use.

This project uses software from Haibin Wen and SUNNYPILOT LLC and is licensed under a custom license requiring permission for use.
