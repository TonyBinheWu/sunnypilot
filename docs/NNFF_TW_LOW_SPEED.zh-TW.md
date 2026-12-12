# NNFF TW Preview 1R2 低速橫向加速度預測

1R2 只擴充離線的 300 ms 橫向加速度預測。使用 [1R](NNFF_TW_RESIDUAL.zh-TW.md) 的原始輸入、時間戳與分組，另讀當下車速乘裝置偏航率，以及先前的車身反應估計。原始 EV6 Flux、1R 前饋分支、車機和 CAN 皆沒有修改。輸出不提供車載或 OTA 載入格式。

## 原因與演算法

1R 將低速誤差特徵正規化再限制幅度。當目標和實際反應分離時，不同大小的誤差可能被映射為相同輸入。1R2 在限制特徵前，先依 EV6 方向盤角度回授分支的原有公式，從期望加速度及摩擦輸入還原控制器當時的橫向加速度估計。這個反推僅適用於 `replay.reconstructed` 所用的車型、設定與資料路徑。

- 以當前估計搭配最近五個模型影格的車速差，按固定曲率下加速度與車速平方的關係，推估六幀後的值。外推車速變化比例限制在 ±15%。歷史不足時使用當下值。
- 取兩幀與五幀前的資料，名目時間分別為 100 和 250 ms。車況無效、影格跳號、時間異常及分段都會切斷歷史。預測時只看當下及先前可用的車身觀測，後續量測只用於訓練或評分。規劃特徵取自當下已發布的 ETCW 計畫。
- 三個小型網路各有 13 個特徵、12 個隱藏單元及 1 個輸出。採無偏置 tanh 和三組固定種子，各訓練 30 輪，取殘差平均。Huber 損失轉折點為 0.05 m/s²。依每趟配對數平方根的倒數加權，30–40 km/h 權重減半。
- 相對運動學估計的修正量限制在 ±0.10 m/s²，對當下期望值的總修正上限沿用 1R 的 ±0.40 m/s²。18–30 km/h 採新預測，30–40 km/h 依三次平滑函數混合。40 km/h 以上逐筆核對與 1R 相同。平滑函數只保證固定輸入下的權重連續，實際相鄰影格仍可能因觀測變化而有跳動。
- 採相同的歷史資料、速度混合和殘差上限，同時比較純運動學估計與脊迴歸。報告另列直接使用當下目標值、維持目前觀測值及 1R 的結果。

## 重現

在專案根目錄使用 Python 3.12 以上、NumPy 2、pycapnp、zstandard 和 pytest。每個私人記錄檔使用 `行程前綴--段號.zst` 格式。確認同一趟行程的前綴一致，避免把同一趟拆到不同組。

```sh
export PYTHONPATH=.:opendbc_repo PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1
python -m pytest -c /dev/null --rootdir=. --noconftest -q tools/dual_track/nnff_tw
python -m tools.dual_track.nnff_tw.motion_replay train /private/ev6/rlogs .analysis/ev6-motion --workers 4 --cross-validation
```

依行程前綴排序。最後兩趟用於比較，倒數第三趟用於 1R 選版。其餘用於擬合。每次新擬合至少需要兩趟具有 40 km/h 以下有效配對的訓練行程。交叉驗證依序輪流留出測試行程，再取前一趟驗證，兩組均不參與該輪擬合。缺少低速樣本的行程不列入低速改善次數。

新目錄內有 `ev6-research.shadow.json`、`ev6-motion.shadow.json` 和 `motion-scores.json`。後者提供兩個檔案的 SHA-256。請另行保留可信的低速模型雜湊，該檔也會綁定 1R 檔案的雜湊。只讀驗證會檢查兩個檔案和權重形狀，對指定資料夾的所有合格行程評分，不重新訓練。

```sh
python -m tools.dual_track.nnff_tw.motion_replay verify /private/ev6/new-rlogs .analysis/ev6-motion --sha256 "$EXPECTED_MOTION_SHA256" --workers 4
```

## 判讀

在相同的 1R 配對起點計算絕對誤差。目標仍為六幀後車速乘裝置偏航率，影格 EOF 時距 300 ±25 ms。P95 依 NumPy 預設線性插值計算，不移除極端誤差。低速欄位為 `slow`，過渡區為 `transition`，其餘為 `unchanged`。另列平均絕對誤差、P99、最大值和逐次省略一段連續資料後的 P95 範圍。範圍反映個別片段的影響，沒有信賴區間的含義。

本研究沿用舊 EV6 紀錄，先前已查看相關結果。重複影格與重疊時間窗具有相關性。18 km/h 以下、不同車款及新行程的表現仍需獨立驗證。不能把此預測誤差視為實際轉向改善。行程、衍生資料、研究權重與完整評分只留在私人環境。
