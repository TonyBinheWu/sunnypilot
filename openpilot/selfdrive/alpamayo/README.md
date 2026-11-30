# lat2v (Nvidia) 與 Chestnut

Carrot 移植自 Asius 的雙前鏡頭 Alpamayo 2 Edge。模型以道路和廣角影像、車輛運動歷史及可用的導航指令產生推理文字和 6.4 秒軌跡。文字供紀錄使用。控制器使用經時間對齊的軌跡導出曲率與加速度。車機的小模型持續提供感知、車道、里程計及備援動作。

## 選擇與硬體驗證

停車驗證時，車機和座艙會依序顯示檢查雙鏡頭錄影、載入 eGPU、預熱推理及比對軌跡。檢查錄影時的數字是片段進度，比對軌跡時的數字是當前樣本序號，共九筆。若錄影索引仍在但影像缺幀，車機會繼續找較早的完整片段。更新後車機會修復舊版遺失的 RX 9060 預編譯圖，並保留已校驗的快取包供下次修復。看到「已儲存，下次開機套用」代表停車回放通過。重新開機後可在座艙的「目前輸出駕駛預測的模型」確認當下使用的模型。

選一次即會儲存安裝要求。C4 可在沒有 eGPU 時先下載到本機。關閉座艙或重新啟動 C4 後，車機會在熄火時接續準備。畫面顯示「已下載，等待接上已供電的 5 Gbps Chestnut」時，接上顯卡並保持 C4 與 Chestnut 供電，車機就會把快取的模型載入 GPU 做錄影回放驗證。改選其他大模型會取消原要求。只有驗證通過才會更改下次開機選用的大模型。

在停車且車機處於 offroad 時，從原生或網頁模型選擇器的大模型清單選擇 **lat2v (Nvidia)**。車機下載固定版本權重、韌體、編譯圖與獨立的 Python 3.12 執行環境。權重和 GPU 物件會核對 SHA-256。使用 OS04C10 雙鏡頭的 comma four 搭配 5 Gbps Chestnut，可為 8 或 16 GiB 的 gfx1200 顯卡執行停車回放驗證。執行時使用 tinygrad 的 USB AMD 後端和 LLVM 22，預設 100 W、兩個擴散步驟。C3X 的原廠雷達輔助可獨立使用。

顯卡韌體回報的顯示記憶體可能略低於標稱容量。回放通過後，匯出的 lat2v 診斷在 `replay.vram_bytes` 保留驅動讀值，`replay.nominal_vram_bytes` 顯示判定的標稱容量。若容量檢查失敗，`installation.detail` 會列出讀值。之前因容量檢查失敗的選擇會在更新並重新開機後自動排回驗證。[固定版 tinygrad 的容量讀取](https://github.com/commaai/tinygrad/blob/89846dcfb383a98ee01cfec3bba440ae7dcf9b1e/tinygrad/runtime/support/am/amdev.py#L357-L365) · [Mesa 的容量換算](https://github.com/chaotic-cx/mesa-mirror/blob/mesa-25.3.0/src/amd/common/ac_gpu_info.c#L71-L77)

C4 會將 LLVM 22 和它需要的 `libz3.so.4` 安裝到 lat2v 專用目錄。模型使用的 Python 會載入固定版本的 tinygrad、LLVM 及雙鏡頭影像前處理函式庫 `fresh-aarch64.so`。這一步可在 Chestnut 尚未接上時完成。舊版若因缺少函式庫而驗證失敗，更新後重新開機會接續原來的選擇，沿用已通過校驗的權重。

使用車電供應 Chestnut 時，停妥並排入 P 檔、解除駕駛輔助，在車機「設定 → 裝置」或座艙「工具 → 使用者／系統」開啟「強制非行車模式（限 P 檔）」。車機確認車速、Panda 停止輸出及駐車狀態後，即可保持顯卡供電完成驗證。離開此模式或失去車況資料即中止準備。同一台 C4 已驗證過的同版安裝可直接選回。

驗證在車機本地讀取已完成的雙鏡頭錄影片段，從最新開始搜尋。用相機幀號、曝光開始與結束時間配對 HEVC 索引，再對齊當時的 CAN、里程計與校正。直行、左彎及右彎各須三個連續的有效視窗。每次推理須在 750 ms 內完成，起始速差上限為 2 m/s。比較其後 1.5 秒的實測移動，前向誤差上限為 2 m、橫向為 0.5 m。這是本移植採用的錄檔篩選門檻。選擇會保留。缺少場景時會等待新的已完成錄影；GPU 不符會顯示驗證錯誤。驗證成功並選用「優先使用外接大模型」後，重新啟動 C4 即可套用。準備記錄和彙總結果位於模型目錄的 lat2v/preparation.log 和 lat2v/replay-result.json。

行駛時監督程式檢查雙鏡頭、小模型與設備健康。modeld 檢查計畫年齡、車速、校正、里程計和曲率限制。接手前需要連續 3 秒可用計畫及未啟用的控制。已啟用控制時若退回小模型，須解除控制且計畫重新穩定才可再切回。車型原有的縱向模式、EPS、Panda、駕駛接管規則仍決定最終輸出。

## 導航輸入

即時推理與停車錄影驗證都讀取畫面使用的 `navInstructionCarrot`。CarrotMan 選用有效的外部導航時會發布當前動作。內建導航接手後，必須有新的有效指示。舉例而言，外部導航顯示前方 93 公尺右轉時，模型輸入 `nav_text` 為 `Turn right in 93m`。模型只接收目前的動作，150 公尺以外仍使用 `Continue straight.`。取消、過期、距離為負或影像曝光後指示已被替換時，也使用預設文字。推理紀錄的 `input.navigation` 與 `input.navigation_text` 可核對該相機幀的導航來源、距離及實際輸入。舊版錄影缺少來源標記時顯示 unknown。

## 行駛畫面的模型判讀

C4 與 C3X 共用字幕邏輯。這版的 lat2v 本機推理支援 C4 + Chestnut。畫面下方只顯示當下採用的模型計畫所附的句子，例如「準備右轉」。底框隨文字大小調整，短句一行，長句最多兩行。遇到駕駛警示、退回小模型或計畫過期時隱藏。模型若只輸出 `<NOMINAL>`，繁體中文顯示「一般行駛」。字幕描述模型的判讀，無法證實號誌、障礙物或路權。

繁體與簡體介面會使用離線機器翻譯。選擇 lat2v 時另下載約 82.5 MB 翻譯模型及固定版本 CPU 套件。翻譯程序使用單執行緒；等待翻譯或安裝失敗時顯示同一計畫的原文，其他介面語言直接顯示原文。字幕的短版顯示會以省略號標示截斷，原始模型文字留在推理紀錄。

翻譯模型為 [Helsinki-NLP 的 OPUS-MT 英譯中模型](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh)，使用[固定版本 CTranslate2 權重](https://huggingface.co/jiangzhuo9357/opus-mt-en-zh-ct2/tree/06fb49e2f6cb0485043ae703a4c2afddd4e700d7)與 OpenCC 繁體轉換。

## 原廠雷達

**低速近距雷達輔助**預設關閉，獨立於模型下載。D 檔、車速大於零且最高 15 km/h 時，已有 radarState 實體雷達關聯的前車在 7 m 內、閉合時間不超過 2 秒、閉合速度大於 0.5 m/s，且同一追蹤 ID 出現三筆不同的新鮮資料時，Carrot 縱向規劃器將正加速度上限降為零。原本較低的減速目標繼續生效。此功能只適用於 openpilot 已啟用直接縱向控制的車型。

側方判定使用同側原廠盲點警示及 radarState 分類的近側雷達目標。沒有目標時，只有支援且啟用的現代／起亞 0x180 或 0x235 角雷達訊息組全部在 200 ms 內更新，才會解除這項側方限制。缺少訊息和舊錄檔都保留為未知。新自動轉彎請求可因此暫緩。lat2v 提出的低速轉彎若側方有目標或資料不足，會退回小模型。模型權重沒有新增雷達輸入，雷達限制位於規劃層。這些量測無法證明巷道兩側牆距、車身掃過空間、前角死角或安全通行寬度。煞停及主動繞障仍需具備相應感測與驗證。

## 驗證範圍與來源

作者在 Asius 裝置記錄的 100 W 道路數值為每秒 3.4 個計畫、推理中位數 115 ms、相機至計畫 258 ms。作者的模型卡也記錄過提前入彎。C4 的效能、熱穩定、閉環轉彎與狹巷障礙物距離需以對應硬體與場地量測。

- [Asius 移植來源，b3690ca](https://github.com/asiusai/openpilot/tree/b3690ca2d9778fba86680f5ef6383a22a7b064aa/openpilot/selfdrive/alpamayo)
- [雙鏡頭 lat2v 權重與模型卡](https://huggingface.co/karelnagel/alpamayo2-edge-lat2v/tree/34c8c070b1557c8df79ebf3688ed0ff840f339a0)
- [NVIDIA Alpamayo 2 Edge 原始碼](https://github.com/NVlabs/alpamayo2-edge/tree/02f55a7aeabc1a2b9f7a80445c08e40bddc89f5e)
- [comma Chestnut 規格](https://comma.ai/shop/chestnut)
- [第三方授權與來源](selected/NOTICE.md)
