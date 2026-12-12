# NNFF TW Preview 1

這一版提供控制器執行紀錄和離線聯合回放。使用既有 KIA_EV6 的 18 維前饋網路，沿用 ETCW Driving TW Preview 1 的離線 16 公尺預測。沒有新訓練權重，也沒有把預覽值接到規劃器、轉向、CAN 或 Panda。只用於離線測試，不能據此認定實車性能或安全性。

後續的 [NNFF TW Preview 1R](NNFF_TW_RESIDUAL.zh-TW.md) 提供獨立離線殘差網路的訓練與驗證。本文的基準回放仍使用原始權重。

## 讀取實際執行狀態

在 `controlsState.lateralControlState.torqueState` 讀取以下欄位。計時和取樣只用於觀察。沒有額外推論、背景服務或控制迴圈內的檔案寫入。資料沿用既有 controlsState 日誌留存和傳輸政策。

| 欄位 | 判讀 |
|---|---|
| `nnffMode` | `unknown` 表示舊資料或缺失。另有 `inactive`、`conventional`、`lite`、`missingModel`、`full`。只有 full 代表完成神經推論 |
| `nnffCalls` | 全版每週期三次，額外誤差分支執行時四次 |
| `nnffStageNs` | 首次網路呼叫至最終前饋，包含中間的誤差混合與輸入組裝。未含前段歷史準備、PID、記錄或影像模型 |
| `nnffFeedforward` | 乘上 PID 的 k_f 前的網路輸出。既有 f 已含增益 |
| `nnffFrameId` | 搭配 `controlsState.lateralPlanMonoTime` 核對 modelV2 影格和發布時間 |
| `nnLog` | 每十個控制週期至多一次，僅 full 寫入最終前饋的 18 個 Float32。空陣列不能用來推斷停用 |

計時不成立或寫入失敗時保留 unknown。神經推論階段達 10 ms 時保留耗時和計數，略過選配的輸入陣列。計時只做診斷，不中斷模型或改變控制權。離線讀取會排除欄位矛盾、錯誤影格及過期樣本。舊 log 的 NNFF 設定和 PID.f 無法證明單幀有執行推論。角度控制車款沒有這組扭矩狀態。

## 本機重現

在已安裝 Python 3.12、NumPy 2、pycapnp、zstandard 與 pytest 的 Linux 環境，於專案根目錄執行。輸入資料夾放單一車款、每檔一段的原始 rlog，檔名以 `.zst` 結尾。開發行程和比較行程分開處理。

```sh
export PYTHONPATH=.:opendbc_repo PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
python -m pytest -c /dev/null --rootdir=. --noconftest -q tools/dual_track/nnff_tw tools/dual_track/etcw_tw/test_preview.py
mkdir -p .analysis/nnff-tw-preview1
OPENBLAS_NUM_THREADS=1 python -m tools.dual_track.nnff_tw /private/ev6/rlogs --workers 4 > .analysis/nnff-tw-preview1/local.json
```

只輸出合併統計。原始紀錄、衍生數據和識別資訊留在私有環境。CI 只用合成資料、公開程式庫中既有的 EV6 網路和原生結構編譯。更新 schema 後要重新建置讀寫兩端。本流程不負責安裝車機。

## 評估口徑

- 核對 KIA_EV6、扭矩控制、方向盤角度回授、有效車況與 D 檔。缺少有效 carParams 的片段只做清點。異車型直接拒絕。排除方向盤接手、方向燈、踏板、變道、CAN 異常與資料斷點。控制訊息的模型時間戳須完全相符且年齡小於 100 ms。車況與側傾分別只用前 30 ms 和 120 ms 內的有效值。
- 彎道以同向偏航率絕對值超過 0.012 rad/s、峰值至少 0.03、持續至少 1.5 秒且兩端回到低偏航定義。影格必須連續，按時間三等分。比較 ETCW 原版與 TW 在 16 公尺的橫向位置預測，參考值由後續車速與偏航積分得到。另列當時期望和實際橫向加速度的絕對差。沒有車道中心實測真值。逐彎計分要求三階段各有配對樣本。
- 高速直線採至少 80 km/h、偏航率絕對值至多 0.008 rad/s、期望和實際橫向加速度絕對值至多 0.25 m/s²，連續兩秒。以不重疊兩秒窗去除線性趨勢，統計方向盤角度 RMS 和峰對峰。反轉由極值回走 0.3° 確認。
- 低速採 5–30 km/h，至少一秒，反轉門檻 1°。另計相鄰控制週期的正規化指令變化和每秒變化率，EPS 回報保留原單位。兩種速度的反轉頻率用次數除以該組連續時段總分鐘數，跨 30 ms 斷點不相減。
- 側傾使用 liveParameters.roll，小於 1° 和至少 2° 分組。裝置垂直加速度沿用 locationd 的軸向格式，採用感測器時間。每秒 80–130 筆且無超過 50 ms 斷點。移除平均後，去掉最大一成絕對值仍有 RMS ≥ 0.5 m/s² 列為持續震動。其餘峰值 ≥ 2.5 列為孤立衝擊，剩餘 RMS < 0.35 列為低震動。側傾含車身姿態，衝擊缺少接縫標註。分組統計會受車速、彎道與懸吊影響。

## 聯合回放的限制

只接受 ETCW 的確切來源和 ID。原版和 TW 共用同一組有後續 16 公尺位移參考的影格，評估標籤不進入預覽器。將每個模型影格連結至第一筆有效控制，排除期間有接手或無效控制的影格。舊資料用記錄的期望與實際橫向加速度、速度、側傾、歷史佇列、模型未來姿態與加速度重建輸入。依 EV6 角度回授路徑令 jerk 為零，假設當前 pitch 為零。前饋對照使用啟動時的 k_f，無法排除行車中設定變化。

16 公尺單點無法重建完整規劃。以圓弧近似 κ = 2y/(16²+y²)，只把 v²Δκ 加到最接近 16/v 秒的一個未來橫向加速度輸入，要求時間差不超過 0.25 秒。另 17 個輸入不變。比較同一份固定 EV6 網路的前饋差值。`joint_etcw_cm` 和 `joint_tw_cm` 對應重建批次，`trace.abs_delta_ff` 只採用有實際取樣的批次。兩者不混算。這是單一輸入的敏感度分析，不能推論換上模型後的閉環轉向改善。

`counts` 提供資料篩選與覆蓋率。每組 `metrics` 包含樣本數、平均、中位數與 P95。缺少適用樣本的指標不輸出，不應顯示成零。測試以實際控制器方法、PID、Flux 網路和 Cap’n Proto 編解碼執行，車況、參數與幾何使用合成測試替身。正式接入前仍需目標裝置時序、記錄量和獨立閉環驗證。
