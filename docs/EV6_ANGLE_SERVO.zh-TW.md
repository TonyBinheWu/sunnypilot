# EV6 Camera SCC 角度伺服

一般版 Kia EV6 在辨識為 CAN-FD HDA II、Camera SCC、扭力型 EPS 且可啟用橫向控制時，才可使用此選項。系統用車輛模型把曲率轉成目標方向盤角度，依角度誤差和 EPS 模型計算扭力。扭力繼續由原有的車輛控制器和 Panda 檢查。來源為 [angle-servo](https://github.com/andy741217/carrotpilot/tree/5672151f87817fc52e099f187f1b183ecc329f32)。

## 設定

在「駕駛控制 → 轉向 → 轉向手感」熄火後變更，下次發動生效。

| 設定 | 選項 |
|---|---|
| EV6 角度伺服（`Ev6AngleServo`） | 關閉、到 85 km/h、到 125 km/h。預設關閉。約 85–90 或 125–130 km/h 之間逐步交回原扭力控制器。85 km/h 以上以模擬調校為主，建議先用「到 85」。 |
| EV6 伺服自動學習（`Ev6ServoLearning`） | 關閉、只學習、自動套用。預設關閉。 |
| 清除 EV6 伺服學習（`Ev6ServoLearningReset`） | 熄火時打開，清除後自動關閉。上一份資料另存為 `.old`。 |

舊的開關檔案 `/data/ev6_angle_servo`、`/data/ev6_servo_85` 會在更新後第一次啟動時轉成設定，之後以設定為準。`/data/ev6_no_highway_damping` 存在時，角度伺服仍略過高速目標抑振。

駕駛施加轉向、車輛回報故障、CAN 資料無效，或啟用低速需求跟隨與自定義轉向力矩時，使用既有扭力控制路徑。重新介入時從實測角度初始化，再逐步混入伺服扭力。

## 自動學習

- 分低、中、高速三段，從過彎時的實際角度和扭力估計力道表的比例。88 km/h 以上方向盤角度太小，不學習。
- 每段需累積 40 秒彎道、至少三個不同分鐘的資料，且前後兩半結果一致才採用。最多改變 25%，行車中每秒最多變動 1%。只調整前饋，回授與扭力上限不變。
- 駕駛施力、轉向故障或未介入時的資料不採用。學習程序停止不影響駕駛。
- 扭力以控制器的 CAN 上限為單位。開啟 `KiaTaco2Torque` 會改變這個比例，因此兩種狀態的學習結果分開保存。設定 `CustomSteerMax` 時暫停學習，也不套用。
- 力道表量測自 ADAS 線束的 384／330 上限。鏡頭 SCC 配置的預設上限為 270，同一指令的實際扭力較小，低速段的學習值可能停在上限。
- 進度在「工具 → 轉向學習進度」。車機上也可執行 `PYTHONPATH=. python3 openpilot/selfdrive/controls/ev6_servo_learner.py --status`。

## 離線驗證

`tools/ev6/test_angle_servo.py` 與 `tools/ev6/test_highway_damping.py` 跑原作者的 EPS 模擬，`tools/ev6/test_servo_learning.py` 以已知參數的模擬轉向驗證學習、上限、重設與資料檢查。`openpilot/selfdrive/controls/tests/test_ev6_angle_servo_integration.py` 驗證車型、接線、扭力限制與回退。`tools/ev6/steer_fit.py` 和 `tools/ev6/steer_wobble.py` 可用於分析既有紀錄；車端的實際轉向表現仍需驗證。

學習功能移植自 [angle-servo 24ee41b99](https://github.com/andy741217/carrotpilot/commit/24ee41b99)。
