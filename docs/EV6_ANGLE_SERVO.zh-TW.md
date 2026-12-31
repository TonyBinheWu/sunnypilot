# 角度伺服（HKG 扭力轉向）

Hyundai、Kia、Genesis 車款使用扭力型 EPS 且可啟用橫向控制時，可使用此選項；角度控制車款不適用。系統用車輛模型把曲率轉成目標方向盤角度，依角度誤差和 EPS 模型計算扭力。扭力繼續由原有的車輛控制器和 Panda 檢查。來源為 [angle-servo](https://github.com/andy741217/carrotpilot/tree/5672151f87817fc52e099f187f1b183ecc329f32)。

## 其他車款如何換算

力道表量測自 EV6。其他車款沒有自己的實測表時，由 `hkg_servo.py` 依下列已知值換算：

- 剛性：與扭力參數 `latAccelFactor`、軸距 × 轉向比成反比。回授增益使用同一比例，維持 EV6 的迴路增益。
- 摩擦、阻尼與側傾：只依 `latAccelFactor`。
- 扭力上限：力道表以 384／330 為單位，換算成該車目前使用的上限（預設、分段扭力或自訂上限）。

剛性比例超出 EV6 的 0.5–2 倍時不啟用。其他車款固定只到 85 km/h，也不使用 EV6 的高速抑振。換算值是估計，請先在安全路段確認，再考慮開啟學習套用。

## 用自己的紀錄量測專用力道表

`tools/ev6/car_table.py` 從行車紀錄算出該車每個車速的剛性、阻尼、摩擦與側傾，取代換算值。熄火後在車機執行：

```
cd /data/openpilot && PYTHONPATH=. python3 tools/ev6/car_table.py
```

只顯示結果，不改變任何設定。結果寫「可以使用」時，加上 `--install` 安裝，下次發動生效；`--remove` 移除並改回換算值。角度伺服仍需自行開啟。也可在電腦上指定紀錄資料夾，用 `--json` 匯出。

- **需要的資料**：op 控制方向、手沒有出力、方向盤轉超過 3 度的彎道。每個車速約 20 秒，來自至少 3 段紀錄，並涵蓋至少 3 個相鄰車速。資料越多越準。
- **不採用的資料**：直線、駕駛出力、轉向故障，以及方向盤急速擺動前後 1 秒。
- **不會採用的結果**：資料太少、前後兩半不一致、沒有比換算值準，或和換算值差超過 0.5–2 倍。
- 資料少的車速會參考相鄰車速與換算值。儲存的是 CAN 扭力，因此調整扭力上限後仍適用。換表後，自動學習會重新開始。
- 表只改變伺服想要的力道。扭力上限、變化率、駕駛介入與 Panda 檢查不變，其他車款仍只到 85 km/h。EV6 已有實測表，工具只顯示比較，不會安裝。

以已知參數的模擬轉向驗證，資料足夠的車速誤差約 1–5%。尚未有其他車款累積足夠紀錄，也尚未實車驗證。

## 分段扭力（`SteerSpeedBands`）

CAN-FD 上限為 25 km/h（7 m/s）以下 384、40 km/h（11 m/s）以上 330，中間平順變化，與 angle-servo 相同。預設開啟，可關閉，也可逐一調整各車速，見 [低速轉向說明](LOW_SPEED_STEERING_SAFETY.zh-TW.md)。力道表會跟著換算；調整上限後，已學習的資料不再適用，會重新學習。angle-servo 的駕駛介入門檻 350 與每 10 ms 增加 10 超出目前 Panda 規則，未採用。

## 設定

在管理首頁「進階維護 → 轉向」停車後變更，或在「駕駛控制 → 轉向 → 轉向手感」熄火後變更，下次發動生效。

| 設定 | 選項 |
|---|---|
| EV6 角度伺服（`Ev6AngleServo`） | 關閉、到 85 km/h、到 125 km/h。預設關閉。約 85–90 或 125–130 km/h 之間逐步交回原扭力控制器。85 km/h 以上以模擬調校為主，建議先用「到 85」。 |
| EV6 伺服自動學習（`Ev6ServoLearning`） | 關閉、只學習、自動套用。預設關閉。 |
| 清除 EV6 伺服學習（`Ev6ServoLearningReset`） | 熄火時打開，清除後自動關閉。上一份資料另存為 `.old`。 |

舊的開關檔案 `/data/ev6_angle_servo`、`/data/ev6_servo_85` 會在更新後第一次啟動時轉成設定，之後以設定為準。`/data/ev6_no_highway_damping` 存在時，角度伺服仍略過高速目標抑振。

駕駛施加轉向、車輛回報故障或 CAN 資料無效時，使用既有扭力控制路徑。自定義轉向力矩（預設開啟）或沒有分段扭力的低速需求跟隨同時開啟時，伺服用到 60 km/h，60–75 km/h 逐步交回，75 km/h 起轉向維持不變。低速需求跟隨若又設定 `CustomSteerMax`，伺服不作用。重新介入時從實測角度初始化，再逐步混入伺服扭力。

## 自動學習

- 分低、中、高速三段，從過彎時的實際角度和扭力估計力道表的比例。88 km/h 以上方向盤角度太小，不學習。
- 每段需累積 40 秒彎道、至少三個不同分鐘的資料，且前後兩半結果一致才採用。最多改變 25%，行車中每秒最多變動 1%。只調整前饋，回授與扭力上限不變。
- 駕駛施力、轉向故障或未介入時的資料不採用。學習程序停止不影響駕駛。
- 每個車款各有自己的學習檔，EV6 的 ADAS 與鏡頭 SCC 接法也分開。
- 扭力以控制器的 CAN 上限為單位。`SteerSpeedBands` 會改變這個比例，因此兩種狀態的學習結果分開保存。設定 `CustomSteerMax` 時暫停學習，也不套用。
- 力道表量測自 ADAS 線束的 384／330 上限。關閉分段扭力時上限為 270，同一指令的實際扭力較小，低速段的學習值可能停在上限。
- 進度在「工具 → 轉向學習進度」。車機上也可執行 `PYTHONPATH=. python3 openpilot/selfdrive/controls/ev6_servo_learner.py --status`。

## 離線驗證

`tools/ev6/test_angle_servo.py` 與 `tools/ev6/test_highway_damping.py` 跑原作者的 EPS 模擬，`tools/ev6/test_servo_learning.py` 以已知參數的模擬轉向驗證學習、上限、重設與資料檢查。`openpilot/selfdrive/controls/tests/test_servo_measure.py` 驗證專用力道表的量測、拒絕條件與損壞檔案。`openpilot/selfdrive/controls/tests/test_ev6_angle_servo_integration.py` 驗證車型、接線、扭力限制與回退。`tools/ev6/steer_fit.py` 和 `tools/ev6/steer_wobble.py` 可用於分析既有紀錄；`tools/ev6/turn_check.py`（熄火後執行 `cd /data/openpilot && PYTHONPATH=. python3 tools/ev6/turn_check.py --at 18:35`）可判斷急彎轉不過是模型要得不夠、被安全限制壓住、力道到頂、沒跟上，還是駕駛介入；車端的實際轉向表現仍需驗證。

學習功能移植自 [angle-servo 24ee41b99](https://github.com/andy741217/carrotpilot/commit/24ee41b99)。
