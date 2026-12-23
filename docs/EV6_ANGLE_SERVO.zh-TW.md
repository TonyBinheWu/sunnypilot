# EV6 Camera SCC 角度伺服

一般版 Kia EV6 在辨識為 CAN-FD HDA II、Camera SCC、扭力型 EPS 且可啟用橫向控制時，才可使用此選項。系統用車輛模型把曲率轉成目標方向盤角度，依角度誤差和 EPS 模型計算扭力。扭力繼續由原有的車輛控制器和 Panda 檢查。來源為 [angle-servo](https://github.com/andy741217/carrotpilot/tree/5672151f87817fc52e099f187f1b183ecc329f32)。

## 開關

- `/data/ev6_angle_servo` 預設不存在。控制程序啟動時讀取此檔案，有檔案時才會建立角度伺服。
- `/data/ev6_servo_85` 存在時，約 85–90 km/h 混回原扭力控制器。其餘情況沿用來源分支約 125–130 km/h 的交接區間。來源分支對 85 km/h 以上的設定以模擬為主。
- `/data/ev6_no_highway_damping` 存在時，角度伺服略過高速目標抑振。
- 駕駛施加轉向、車輛回報故障、CAN 資料無效，或啟用低速轉向餘量與自訂扭力時，使用既有扭力控制路徑。重新介入時從實測角度初始化，再逐步混入伺服扭力。

## 離線驗證

`tools/ev6/test_angle_servo.py` 與 `tools/ev6/test_highway_damping.py` 跑原作者的 EPS 模擬。`openpilot/selfdrive/controls/tests/test_ev6_angle_servo_integration.py` 驗證車型、接線、扭力限制與回退。`tools/ev6/steer_fit.py` 和 `tools/ev6/steer_wobble.py` 可用於分析既有紀錄；車端的實際轉向表現仍需驗證。
