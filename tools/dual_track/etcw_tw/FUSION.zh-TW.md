[下載 Fusion TW v2 桌機回放包與使用說明](FUSION_V2.zh-TW.md)

# Fusion TW 第一輪離線驗證

ETCW Driving Full View TW Dual 是基準和接受微調的模型。每款教師模型分開回放相同時間的雙鏡頭畫面，各自重建歷史狀態。訓練時只採用比 Dual 更接近實測加速度的縱向建議。較差的建議保留基準值，有效建議方向衝突時整幀保留基準值。以既有的[蒸餾方法](DISTILL.zh-TW.md)擬合縱向輸出層的 512 個 FP16 係數。推論時無須同時載入教師模型。

| 模型 | 本輪狀態 | 輸入限制 |
| --- | --- | --- |
| ETCW Dual | 已回放原版與候選版 | 兩路 512 × 256，保留 Dual 邊緣取樣 |
| Shredded Cheddar 910 | 已比對原始模型參考輸出並回放 | 另外使用號誌影像及單一速限欄位 |
| Medium Medium Medium Kronos 935 | 已檢查編譯檔介面，未取得可驗證的 ONNX | 速限及 32 個雷達目標共用 162 個欄位，可用停車回放補足 |
| Fidx Driving Model 876 | 已檢查編譯檔介面，尚未在外接 AMD 執行 | 停車回放固定 FIDX 為 3 秒 |

本輪沒有新增原生 512 × 352 取樣、雷達、速限或可調 FIDX 輸入。要讓學生模型直接讀到這些資料，還需要相應的輸入層、訓練資料和獨立驗證。車機選單與現有駕駛模型不變。

## 台灣 EV6 資料

每段暖機 132 幀，再評分 40 幀。開發組 6 段共 240 幀，其中 92 幀採納 Cheddar 修正。驗證組 8 段來自另外的行程，合計 320 個評分影格。以車輛參數決定預測時間點，在該點前後 25 毫秒取實測加速度平均值，排除縱向輔助介入的標記區間。驗證組含暖機共 1,376 幀，逐段比對除縱向動作外的模型輸出雜湊，包含轉向在內均一致。

下表為桌機 CUDA 回放的加速度平均絕對誤差，單位 m/s²。末欄比較各組最大絕對誤差。

| 場景 | Dual | Cheddar | Fusion TW | 改善段數 | 最大誤差 Dual → Fusion |
| --- | ---: | ---: | ---: | ---: | ---: |
| 路口 | 0.3036 | 0.3478 | 0.3025 | 1/2 | 0.9909 → 1.0123 |
| 機車穿插 | 0.3828 | 0.3319 | 0.3457 | 2/3 | 1.0354 → 1.0958 |
| 對向來車 | 0.6745 | 0.8777 | 0.6424 | 2/3 | 2.2948 → 2.1952 |
| 整體 | 0.4724 | 0.5405 | 0.4461 | 5/8 | 2.2948 → 2.1952 |

這批既有片段已用於先前研究，無法代表未見路況。全部 2,408 幀在目前回放流程下均無有效速限或雷達目標。三段平均誤差增加，且路口及機車場景最大誤差上升。下一輪需用未參與選模的行程，補足有效速限和新鮮雷達資料，分別測試有無各個教師的影響，並核對誤加速、煞停、延遲及掉幀。這些數據無法證明實車避障或煞停能力。

## 重現方式

沿用[場景回放](SCENES_TW.zh-TW.md)的資料集和分組清單，在桌機使用全新的私人輸出目錄。

```bash
python -m tools.dual_track.etcw_tw.fusion \
  --dataset "$DATASETS" --panel "$PANEL" --onnx "$ETCW_ONNX" \
  --cheddar "$CHEDDAR_PKL" "$CHEDDAR_ONNX" --output "$NEW_OUTPUT"
```

輸出 summary.json 與 offline-row.npy，後者是完整縱向係數列。本輪檔案的 SHA-256 為 d780e4f48f95cb88023541e00897d81b829bec2ff5e574c7cee2e1c0f776794f。權重、原始影像、回放封包與行程識別資料都留在私人儲存區。

桌機可用下列命令準備每段約 97 MiB 的私人影像封包。

```bash
python -m tools.dual_track.etcw_tw.fusion_replay --output "$PRIVATE" prepare "$DATASETS" "$PANEL"
```

僅在符合停車與供電條件、已安裝對應模型的獨立裝置，逐段執行下列命令。每段都以獨立程序執行。Kronos 使用內建 QCOM，FIDX 需 C4 和受供電保護的 Chestnut。任一檢查失敗就停止，工具不會發送控制訊息。

```bash
python -m tools.dual_track.etcw_tw.fusion_replay --output "$CAPTURES/0.json" capture kronos "$PRIVATE/0.bin"
```

兩款模型各用獨立目錄，FIDX 將命令中的 kronos 換成 fidx。每個目錄都需涵蓋清單的所有片段。回到桌機，於第一條命令加入 `--kronos-captures "$KRONOS_RESULTS" --fidx-captures "$FIDX_RESULTS"`。匯入會核對模型和影像封包雜湊、預測時間點和輸出長度。若已有相符的 Kronos 原始圖，也可用 `--kronos "$KRONOS_PKL" "$KRONOS_ONNX"` 取代 Kronos 的回放目錄。

## 雷達資料與後續迭代

車機現有的 radarcan 和 loggerd 已將 liveTracks 寫入完整的 rlog。保留同一片段的 rlog.zst、fcamera.hevc 和 ecamera.hevc 即可進行雙鏡頭比對。只有 qlog 或畫面上的車輛圖示無法取代原始雷達資料。車機沒有新增常駐程序，也不會自行改寫模型、開啟上傳或更改純視覺設定。

桌機可持續掃描獲准用於這項研究的私人資料夾。僅使用完成匯入的資料，現有上傳授權與資料用途維持原約定，請勿指向所有車友共用的目錄。

```bash
python -m tools.dual_track.etcw_tw.radar_index "$PRIVATE_DATASETS" "$PRIVATE_OUTPUT/native.json" --watch
```

程序執行期間每五分鐘更新一次，也可省略 `--watch` 執行單次。索引必須放在資料集外。初次掃描核對檔案摘要，之後依清單及檔案狀態更新異動的片段，移除已消失的項目。可用 `--panel "$PANEL"` 限定片段。每段只建議一個候選起點，要求有連續的暖機與評分影格、有效的實車加速度，以及未介入縱向輔助的標記區間。保留無雷達資料的統計，避免只看成功案例。片段仍需人工檢視、按行程分組，固定既有驗證集後再做離線比較。

### 舊 EV6 回放

第一輪 14 段的原生 liveTracks 有 16,803 則訊息，全部沒有目標。原始 CAN 卻保留前雷達和角雷達資料。舊資料離線還原需使用本分支的 opendbc、已生成的 Hyundai CAN-FD radar 和 corner radar 180 DBC。無法確認車型、旗標、側向符號、來源或完整掃描時不補值。不同接收通道若有同一組訊息，僅採用同時、完整、內容逐位元組一致的一份。前雷達採用過去 70 毫秒內的掃描，角雷達採用過去 55 毫秒內的掃描，不從未來取值。有效空掃描和缺資料都不能證明道路淨空。

```bash
python -m tools.dual_track.etcw_tw.radar_index "$DATASETS" "$PRIVATE_OUTPUT/recovered.json" --panel "$PANEL" --recover-ev6
python -m tools.dual_track.etcw_tw.fusion_replay --output "$KRONOS_PRIVATE" prepare "$DATASETS" "$PANEL" --recover-ev6
```

僅在整段原生目標為空且車型參數明示雷達不可用的歷史 EV6 使用此模式。對 Kronos 回放結果執行 fusion 時也要加 `--recover-ev6`，封包雜湊不符會拒收。FIDX 仍用原生封包。新行程保留原生目標與各自資料來源，舊資料還原結果要分開評估。速限依序檢查 navInstructionCarrot 和 navInstruction，拒絕過期的來源時間和無效速限。

| 已選情境 | 評分影格 | 含可封裝雷達目標 | 缺少目標 |
| --- | ---: | ---: | ---: |
| 路口 | 160 | 109 | 51 |
| 機車穿插 | 200 | 198 | 2 |
| 對向來車 | 200 | 196 | 4 |
| 合計 | 560 | 503 | 57 |

含暖機共 2,408 幀，2,257 幀有可封裝的雷達目標，速限仍為零筆。另以兩段原生雷達紀錄交叉比對。前雷達 1,905 筆有目標的訊息中能對齊 1,025 筆，角雷達 2,342 筆中能對齊 1,356 筆。排除不完整或跨輪次的掃描後，所有可比對組的縱向距離、橫向位置、相對速度和加速度四捨五入至小數第三位均相符。這只驗證解碼與封包，尚未執行 Kronos 實機推論，也不改變前一輪的蒸餾結果。
## 第二輪 C4 停車回放與雷達對照

C4 內建 GPU 分別執行原始輸入與雷達欄位歸零的 Kronos 935。每次重設歷史，保留雙鏡頭、時序和速限欄位。桌機從原始紀錄重建輸入，按片段核對兩組雜湊。14 段共 560 個評分影格，503 幀有雷達目標，兩組橫向及縱向動作均沒有差異。另選一段機車穿插進行逐幀 GPU 輸入讀回與重跑，含暖機 172 幀，全輸出雜湊一致。這批資料無法證明雷達能改善模型預測，仍需另外驗證新行程的原生訊號。

```bash
# C4 停車維護期間單段回放，每段分開執行。逐幀讀回可加 --audit。
python -m tools.dual_track.etcw_tw.fusion_replay --output "$CAPTURES/0.json" capture kronos "$KRONOS_PRIVATE/0.bin" --paired --model-path "$VERIFIED_PKL"
# 桌機取得所有片段的結果後執行
python -m tools.dual_track.etcw_tw.radar_ab --dataset "$DATASETS" --panel "$PANEL" --captures "$CAPTURES" --recover-ev6 --output "$PRIVATE_OUTPUT/ab.json"
```

沿用第一輪分組，加入 Kronos 和 Cheddar 兩個教師模型後，開發組有 118 幀採納修正。8 段驗證組的加速度平均絕對誤差由第一輪 0.4461 降至 0.4441 m/s²，原始 Dual 為 0.4724。5 段優於原始 Dual，路口與機車穿插最大誤差仍分別增加至 1.0099 與 1.0961 m/s²。其餘輸出雜湊不變。這個離線候選版本沒有部署到車機，不能將差異歸因於雷達。
