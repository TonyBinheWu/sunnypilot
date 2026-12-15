# 路口離線回放與 ETCW 輸入比較

以下工具只用於離線研究。原始影片、車輛紀錄、標註、校正、模型及個案結果均保留在版本庫外或私有的 `.analysis`。不將結果送入規劃器。

## 共用的停止線定義

- `line_id` 在同一次接近路口期間固定。`line_kind` 僅接受機車停等區靠來車方向的汽車停止線 `box_near` 或一般汽車停止線 `car_stop`。排除停等區遠側線、行穿線及無法確認的位置。
- `line_m` 是曝光時車頭最前端至標線近緣沿行進方向的有號公尺數，未到為正，接觸為零。須獨立量測，`uncertainty_m` 是涵蓋標定、同步、車頭基準等誤差的界限，實驗只接受 0～0.5 公尺。缺乏量測不得填零。
- 相鄰及自起始點累積的距離變化，都要符合速度的梯形積分。超出兩端量測誤差加 0.25 公尺時排除。這是短距直行的資料一致性檢查，不能靠車速積分產生缺少的距離。

## 黃燈預備收油

在專案根目錄執行 `python -m tools.signal_analysis.replay_yellow_coast samples.jsonl`。工具只讀取本機 JSONL，每次執行限一段連續紀錄，不讀寫車機或即時訊息。結果只能用於檢查假設。

每行代表一個新曝光及對應的計畫。用 modelMonoTime 對應 modelV2 訊息，再比對相機 frameId 和 timestampEof，禁止用接收時間湊對。車況只取計畫產生前的有效資料。

```json
{"frame":1,"eof":100.0,"now":100.06,"speed":10.0,"target":0.6,"eligible":true,"color":"green","head":"signal-a","confirmed_straight":true,"steady":true,"clear_view":true,"line_m":60.0,"line_id":"stop-a","line_kind":"box_near","uncertainty_m":0.1}
```

- frame 是曝光幀號，eof 和 now 分別是同一時基的曝光結束及計畫時間（秒）。speed 以 m/s、target 以 m/s² 計。
- eligible 由回放資料提供，須核對接管、煞車、油門、縱向啟用、前碰撞警告、停車狀態、CAN、模型和訊息時效。資料不全時填 false。
- head 是穩定燈頭識別碼。confirmed_straight 要求獨立確認本車道直行適用性。steady 代表已排除閃光。clear_view 要求無遮擋與衝突。line_m 需要獨立確認車頭到汽車停止線的剩餘距離，不能用燈頭距離、模型終點、地圖或影像框代替。
- 缺少以上場景證據時保留預設值。這些欄位須以當下可得的證據填寫。禁止將日後才知道的紅燈、最後停車點或人工標註當成即時辨識能力。

實驗要求同一燈頭連續綠燈至少 300 ms，接續至少三個黃燈曝光且橫跨 100 ms。間隔或資料年齡超過 150 ms、重複、掉序、灰區或不符合條件即停止比較。以剩餘距離扣除量測誤差後除以車速，再減去資料年齡，少於 3 秒時排除，這個門檻未驗證為安全停車距離。

比較窗最多兩秒。正加速度上限以每秒 0.8 m/s² 的速率向零收斂，保留原本更低的目標。只比較同一窗內相鄰時間點，以前一筆差值乘時間間隔累加為 positive_target_integral_removed_mps。此數值未經車輛動力學模擬。零加速度目標不等於油門踏板歸零。離開比較窗後的原始數據僅作基準，不可直接用於恢復加速。此實驗沒有控制輸出、接管策略或道路放行條件。

## 紅燈停止位置

執行 `python -m tools.signal_analysis.replay_stop_boundary stop.jsonl`。每次提供一個完整直行紅燈事件，從移動中開始，涵蓋停車後可能再次前移的全段。下列只示範一列。

```json
{"frame":1,"eof":100.0,"speed":2.0,"line_id":"stop-a","line_kind":"box_near","line_m":3.0,"uncertainty_m":0.1,"stopped":false,"verified_red":true,"uninterrupted":true}
```

`verified_red` 須確認本車道直行紅燈，`uninterrupted` 須確認資料連續、無人為接管或控制模式切換。`stopped` 是獨立的靜止狀態。最後須連續靜止且車速不高於 0.1 m/s 至少 0.6 秒。全段最小間距的下界大於零才標記 `clear`，上界小於等於零標記 `touch_or_cross`。不完整、誤差區間跨零或證據衝突為 `unknown`。結論僅適用於提供的取樣點，無法代替連續實測。

## 影片人工複核

```sh
python -m tools.signal_analysis.replay_box_edges video.ts timeline.json --start 0 --rows 185 220 --columns 100 300
```

需安裝 OpenCV 與 NumPy。時間軸是逐幀 JSON 陣列，例 `[{"index":0,"frame":1001,"eof":12.05}]`。每個解碼影格都要對應從零起算的 index、相機幀號與曝光結束秒數。不要用播放器時間替代。若解碼長度與時間軸不一致，捨棄整次輸出。

人工確認起始影格兩條橫向標線，依序填遠側、近側亮帶的中心列及橫向取樣範圍（不含右界）。只在有限鄰域內比對對比與橫向支持度。遮擋、歧義、跳幀或失鎖會令後續兩者皆輸出 null，需重新人工複核。輸出單位是像素，無法單獨判定標線語意、漆面近緣或車頭間距，禁止直接填入 `line_m`。

## 原版 ETCW 對照

```sh
python -m tools.dual_track.etcw_tw.full_view DATASET --model ETCW.pkl --dual
python -m tools.dual_track.etcw_tw.full_view DATASET --model ETCW.pkl --dual --stock-lower
python -m tools.dual_track.etcw_tw.full_view DATASET --model ETCW.pkl --etcw2144
python -m tools.dual_track.etcw_tw.full_view DATASET --model ETCW.pkl --etcw2144 --stock-lower
```

依 [ETCW 回放說明](../dual_track/etcw_tw/FULL_VIEW_TW.zh-TW.md) 準備同步原始雙鏡頭及相同校正、模型和片段。先比較各自現行取樣與原版，再比較候選取樣與原版。指定 `--stock-lower` 時，512×256 輸入的 ROAD 自第 40 列及 WIDE 自第 144 列（零起算）起，全寬保留原版索引，包含亮度及色度。上方平滑調整取樣位移，全程使用同一規則，含推論時的 132 幀暖機。

`road_lower_changed_fraction` 與 `wide_lower_changed_fraction` 是該區域相對原版變動的索引比例。兩者為零仍可能因上方視野與模型歷史不同而改變輸出。上述指令預設只比較輸入，須核對 `model_executed`。模型輸出差異與固定紀錄的實測停點也無法推算替代模型閉迴路的停車位置。
