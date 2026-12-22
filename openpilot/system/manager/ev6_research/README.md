# EV6 雷達研究 V2

測試分支在 EV6 行車時自動訂閱 can。只供資料研究，不能用來判斷變換車道是否安全。完全不需要啟動顯示工具。

* 每五分鐘一份 /data/ev6_radar/ev6_v2_*.csv.gz。每秒檢查舊版和新版檔案合計約 512 MiB 的上限與 3 GiB 可用空間，下次檢查時暫停，不自動刪檔。
* 在資料夾建立 PAUSE 空檔可暫停，移走該檔可恢復。停車等行車程序停止後才複製檔案。跨開機請分資料夾保存，mono_ns 為單次開機時間軸。
* 乘客可用 SSH 查看 0x180 系列實驗數值。駕駛行駛中請勿操作。

```sh
cd /data/openpilot
PYTHONPATH=/data/openpilot python3 openpilot/system/manager/ev6_research/view.py
```

電腦上執行 python3 view.py 資料夾名稱 可從同一次開機的完整壓縮檔輸出 windows.csv，覆寫同名匯出檔。保留各事件前後五秒內已有的所有樣本。NEAR_ZERO 表示品質非零、同物件編號在 200 ms 內從 X > 0.2 進入 X ≤ 0.2 m。編號可能重用或反覆跨界。BCW_CHANGE 包含狀態變化和首次非零狀態。兩者均不保證有後車。

Bus 1 的 0x180–184 每包兩列，X、Y、Vx 依原始 DBC。0x1B6–1B9、0x1FB 試套相同格式，所有欄位都未驗證。0x210–21F 兩列為前雷達對照。未篩除空槽，hex 會重複。0x241–24F、0x279–287 為 24 bytes，從 bit 64 同時計算 u11 到 u14，guess11_m 排除 2047。其他組保留原始資料。Bus 0 0x1BA 和 Bus 2 0x1A0 分別用於盲點與 ACC 對照。

四份 DBC 單獨載入，僅用於 Bus 1，不要替換正式 DBC。signed13、signed14、offset、direction 分別測試二補數、位移與符號旗標。direction 的正負由 decoder.py 套用，DBC 僅提供大小與旗標。24 bytes 系列分別保存 13、14、12、11 位原始欄位。負值本身無法證明後車存在。

開發驗證可執行 python3 check.py（需 cantools）。python3 make_dbc.py 可重新產生四份 DBC。

## 後角雷達研究畫面

0x241–24F 與 0x279–287 暫列前角候選，只留在背景作對照。左右來源尚未確定。

L/R Vx 以車頭為 X 零點，顯示 corner180 中 X 在 0 至 0.2 m、橫向距離在 1.4 至 4.5 m 的側方目標。各側選橫向最近的一筆。正值表示相對本車往前，負值表示相對往後，單位 m/s。雙橫線表示沒有符合條件的資料，不代表安全。

RX 為 Bus 1 過去 250 ms 收到的不同 32-byte ID 數量。三組分別是 0x1B6–1B9、0x1FB、0x2BB–2BE。來源尚未確認，不能解讀為車輛數。後車座標仍待驗證。

## 車側首次出現測試

以 Bus 1 0x180–184 品質非零的物件編號追蹤。新編號或中斷超過 250 ms 後，首次出現在 X ≤ 5 m、橫向 1.4–4.5 m、相對縱速 0.5–45 m/s 的物件，持續往前至少 0.3 m（50 ms 至 1 s）才標記 SIDE_ENTRY_L/R。車機研究頁以藍字顯示兩秒，暫時取代 RX 列。UI 和紀錄器各自取樣，畫面可能漏掉事件。正 Y 暫當左側。換 ID、資料中斷或切入都可能觸發，不能據此確認超車或安全空隙。

停車後將同一開機的壓縮檔複製到電腦同一資料夾，在本目錄執行 python3 view.py 資料夾路徑。除了 windows.csv，還會覆寫 approach.csv。每個新事件對應 36 列，包含前 5 秒同側 BCW 是否曾為 1 或 2，空白表示沒有可用樣本。三組未知 ID 在 bit 64 和 192 試讀正距離（11 位 × 0.1、13 位 × 0.05）。falling_candidate=1 表示事件前最近一段連續非零讀值在接近零時整體下降。未確認欄位意義，亦未確定是否與同一物件有關。僅作事後篩選，未向車機顯示推測的後車。舊版無 SIDE_ENTRY 標記的檔案只會產生表頭。

## C4 左右分區追蹤

在 EV6 鳥瞰頁，每側最多一個分區提示。橘點表示相鄰分區有穩定回波。左紫、右紅空心框表示同側 BCW 與回波同時成立，左側另需通過下方的時間篩選。框線斷開表示 BCW 已解除或逾時，回波仍在延續。數字前的 ~ 表示近期三次讀值的中位數。左框有兩個顯示位置，代表 V3 掃描分區，無法用來判斷車尾間距、車道或變換車道的安全性。

- Bus 1 的 0x270–277、0x288–28F 分別暫列左、右。每側 56 區。ev6_scan_v2.dbc 描述 16 個訊息各 7 筆 RANGE_EST、CODE、FLAG。方向、角度、物件身分仍待校準。舊 XY 投影使用重疊的位元，僅供舊紀錄對照。
- Bus 0 的 0x1BA 只接受同側狀態 1、2，時效 150 ms。ev6_rear_status.dbc 摘錄 Carrot opendbc 4c383ff 的 BCW 及 0x1EA 後方欄位。距離上限按位元寬度計算。分開觀察來源 2 與 128，後者是本機發送回送。此 DBC 僅供解碼，無完整控制欄位。
- 0–48 區需在 25 ms 內收齊（包含後方 0–13 區）。相鄰兩筆需要 FLAG=2、CODE 非 13、估距 1–10 m 且相差不超過 0.75 m。在 0–24 區、6.3 m 內選最近的一筆起始。至少三次觀測且橫跨 60 ms 才顯示。每次在前次分區 −3 至 +7、距離差 1 m 內選最近回波，顯示最近三次距離中位數。
- BCW 解除後，若仍有新回波，每 450 ms 內需有分區前進至少兩格或估距變化至少 0.25 m 才延長框線，最多延續 1.2 秒，再退回橘點。最後一次匹配滿 250 ms 即消失。前方同側新進入事件會清除已推進至第 28 區以上的近期提示。這些都是顯示用假設。
- rlog 的 customReservedRawData0 內 EV6_XY_V1.rear_tracks 包含 L、R。空值表示未達門檻。t 和 start 是觀測與起始時間（ns），slot 是最近分區，raw 是中位數（暫按 cm），state 是 dot、bcw 或 follow。供 C4 與回放使用，未寫入 radarTracks 或車輛控制。例外：state 為 bcw/follow 時，card 會把候選交給 opendbc，填原廠儀表 0x1EA 的格（相機已顯示的格不覆蓋；與前角物件同格時比距離，後掃描近 5 m 以上才勝出，避免遠處前角物件擋住通過中的車）：後方填 LR/RR、車到側前方（x>0.2）改填 LF/RF 交接，dot 狀態不填。座標另加暫定校準：縱向與橫向各往外 0.5 m（橫向 clamp 6.3 m）；track 橫向超過 6.3 m（例如再外一條車道）時貼邊顯示並保留真實縱向位置，不退回名義位置，超過 9 m 才不填。BCW 已亮但 scan track 尚未取得時（遠處 FLAG=2 回波是間歇 burst、raw 超過 seed 上限，rlog 實測晚約 6 秒），payload 的 bcw_sides 會讓 card 先以名義位置（x=−8.5 m、橫向 2.8 m，校準後 −9.0／3.3 m）填 LR/RR，圖示從後方遠處以 0.6 m/s 起步、0.32 m/s² 加速（上限 2.6 m/s、停在 −1.2 m）連續往前開進來，track 取得後融合接手，不直接把車放在旁邊；C4 顯示不因此改變。card 另以 RearClusterSmoother 做連續移動平滑：由 scan track 的 x 變化估計相對速度（alpha-beta，vx clamp −10～15 m/s），card 每圈以 vx 外推位置，圖示連續往前滑而不是跳格；量測修正每幀上限 0.45 m，名義位置→track 取得約 0.5 秒融合不 snap。名義位置不再固定，見上；track 遺失但 BCW 還亮時保留目前位置不跳回名義點。前後格交接遲滯（x 明確越界維持 2 幀且濾波位置過死區才換格）避免閃爍；掉幀 hold 0.3 秒，通過中（vx>0.5 m/s）的車外推 hold 最多 1.0 秒，橋接 follow 到期到 corner 雷達接手，避免車到旁邊消失。

## V3 分區幾何與座標紀錄

ev6_scan_v3.dbc 是獨立的讀取用檔案，包含 16 個掃描訊息與 0x1BA、0x1EA。不要和 V2 或其他同 ID 的 DBC 合併。每側從 0 重新編號。左側 0x270–277，右側 0x288–28F。每訊息七格，位元配置沿用 V2。0x272 與 0x28A 各自在第 19、20 格之間跨過兩種幾何。忽略 raw=0、raw≥8000 或 CODE=13。

輪速對照支持以下分段假設。X 向前，Y 向左，單位為公尺。原點取兩段相接處，未校準到前保桿、後保桿或車輛中心。負 X 只表示落在假設原點後面。格中心是近似位置，同一格可能出現不同反射物。

| 分區 j | 讀數 d = raw / 100 | X | Y（左正右負） |
| --- | --- | --- | --- |
| 0–19 | Y_MAG_EST，橫向距離量值 | (j − 19.5) × 0.5 | ±d |
| 20–55 | RANGE_EST，扇形徑向距離 | d × sin θ | ±d × cos θ |

θ = (j − 19.5) × 2.5°，由側向朝前量。每格的 DBC 註解列出 X 中心或角度。三角換算由 sector_geometry.py 處理。這個模型修正 V2 將所有讀數解釋為徑向距離的做法。C4 保留原本的中位數顯示，過渡時三筆讀數可能跨越兩段。

新紀錄中 EV6_XY_V1.rear_tracks 每側新增 sample_raw、scan_x_est_m、scan_y_est_m，取自同次掃描的原始值及分區。raw 仍是 C4 三筆中位數。請勿把 raw 與當前分區混算。歷史資料請由 can 回放。新欄位不改變追蹤門檻、radarTracks 或車輛控制；scan_x_est_m/scan_y_est_m 另供上述原廠儀表四格填值使用。

### 左側紫框的分區切換

左側候選首次與 BCW 重疊時保留橘點。通過時間篩選後，C4 依 V3 掃描分區顯示紫框。BCW 解除後仍在有效追蹤期間則顯示斷框。前區在上，後區在下。這兩個位置只區分掃描原點前後，不代表已通過車頭或已離開盲區。未分區、只有橘點、舊版資料及右側提示都維持原來的位置。

- 同一條左側候選在最近 250 ms 內需有至少四筆不同時間的有效掃描，第一筆到最後一筆需相隔至少 180 ms。只計入 bcw 或 follow 期間的實際觀測。畫面更新、重複時間戳或只收到 BCW 都不計入。短暫候選仍保留橘點和原始資料。這個門檻只用於首次顯示紫框，通過後沿用既有追蹤逾時條件。
- 以同次掃描的 slot 與 sample_raw 計算 X。首次 X > 0.2 m 判為前區，X < −0.2 m 判為後區。切到另一區需連續觀測滿 250 ms。回到原區、進入中間帶或樣本間隔超過 85 ms 會中止計時。相同時間戳不重複計時。距最後有效追蹤樣本滿 250 ms，標記消失。
- rear_tracks.L.scan_zone 包含是否已通過首次顯示門檻 ready、樣本時間 t、當下分區 observed、穩定分區 stable 和等待切換的 pending_ms。首次顯示與分區切換分開計時。前角事件接手、追蹤狀態退回 dot 或重新追蹤時清除狀態。舊紀錄若無 ready 欄位，維持原有顯示。
- 從原始 can 重算的指令與對照條件見 tools/ev6/HANDOFF.md。測試用的橫向偏移量只出現在離線對照表。未變更原廠儀表、CAN 發送或控制。

### 離線重現

在專案根目錄執行，同一行程的檔案依時間排序。

    python -m tools.ev6.scan_v3 --dbc > /tmp/ev6_scan_v3.dbc
    python -m tools.ev6.scan_v3 /path/to/rlog.zst > scan_xy.csv
    python -m tools.ev6.sector_calibration --side L /path/to/rlog.zst > geometry.csv

scan_xy.csv 列出可解讀的所有分區，不代表車輛數。geometry.csv 只以 FLAG=1 作為背景回波候選，對照 0xA0 四輪平均速度。strip 比較車行進 0.5、1、1.5、2 m 後，相近讀值最常移動多少格。fan 比較每格相鄰掃描讀值減少量除以本車行進距離的眾數與 sin θ。votes 為參與統計的樣本數，樣本會重疊。這兩種檢查可測相對幾何，無法證明 FLAG=2 的分類、座標絕對偏移或與前角雷達共用物件身分。

corner 雷達物件（corner180/235/430）同樣以 XY＋相對速度連續顯示（CornerClusterSmoother）：vx 取 radar point 的 vRel 並與 XY 微分估計融合，card 每圈以 vx 外推；超車時被超車輛順順往後退、經側邊進 LR/RR 後格顯示到離開範圍，旁邊首次出現的物件先偏移 2 m 再融合進位（漸入不 pop-in）；量測中斷時移動中物件外推 hold 最多 1.0 秒、慢速 0.3 秒後移除。opendbc 填值規則不變（相機格不覆蓋、後掃描近 5 m 以上勝出），不需 bump。

後掃描合成 track（trackId 2000/2001、radarSource rearScan、XY＋估計 vRel）另外注入 radarTracks 的 points/displayPoints 供 C4 顯示；BCW 名義點是儀表顯示用的假位置，不注入。radard 忽略 dRel < 0 的點，後方 track 不會成為 leadOne/leadTwo、不影響縱向控制；車通過到側前方後與既有 corner 相鄰車道點同級。需要 opendbc RadarSource 新增 rearScan enum，bump 前注入會被 card 的例外保護跳過（僅不顯示，不影響其他功能）。

兩側相鄰車道統一軌跡（SideLaneTracker，card 每圈更新）：左右各一條融合 track，把後掃描與 corner 雷達同一台車的量測關聯融合（gate |dx|≤4 m、|dy|≤2.5 m，corner 權重 1.0、scan 0.6；無 scan 時取最近的相鄰車道 corner 物件），狀態含 XY、vx/vy、約 3 秒軌跡歷史與 0.5/1.0 秒預測。行駛狀態機：approaching（後方接近）→ passing（並行往前超）→ leaving（離開範圍），alongside（旁邊同速），falling_behind（被本車超越往後退），none；轉換有遲滯＋0.2 秒 dwell 不跳動。原廠儀表每側只顯示融合後的一點（被吸收的 corner 物件不再重複顯示，其他 corner 物件照常）；radarTracks 只注入有真實後掃描量測參與的融合點（trackId 2000/2001），BCW 名義點與純 corner track 不注入。狀態與軌跡暴露在 card 的 `ev6_side_lane_tracks`（同時掛 `CI.CS.ev6_side_lane_tracks`）供 C4/debug：每側 state、x、y、vx、vy、age_s、meas_age_s、sources、nominal、quality、history（相對時間 XY）、prediction。display-only，radard dRel<0 硬過濾不變。

後掃描原生 parser（radartrack 分支）：sector 解碼、paired returns、SectorTrack 與 BCW gating 已移植到 opendbc Hyundai RadarInterface（`opendbc/car/hyundai/rear_scan.py`，DBC 為 `hyundai_canfd_rear_scan.dbc`），邏輯與 ev6_xy 研究版一致，BCW-confirmed track 以 trackId 2000/2001、既有 corner430 來源標籤進 radarTracks（不改 capnp schema，新 enum 曾造成車機開不了機）。card 優先用 parser 點餵 SideLaneTracker/儀表，BCW 名義點改由 card 直接讀 0x1BA 產生（display-only，不進 radarTracks）；ev6_xy payload 僅在 parser 近 1 秒無 track 時 fallback，研究畫面（紫/紅框）照常。rlog_2/rlog_1 shadow 回放：parser 與 payload 的 bcw/follow 時段一致、狀態全吻合，XY 差異僅來自 payload 發布節流的新鮮度（max 約 0.55 m）。
