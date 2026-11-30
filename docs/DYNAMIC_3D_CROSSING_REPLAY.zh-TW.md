# 動態 3D 橫穿回放

原生畫面以相機校正將可見地面接觸點投影到車身座標，再扣除自車平移與轉彎。新版會在連續影像中核對同一物件的紋理、雙向光流與地面位移。移動速度較快時，較遠的候選還要通過外觀和唯一配對檢查。來源時鐘不連續會清除歷史。箭頭顯示估計行進方向，車體也沿這個方向排列。行人的箭頭表示步行方向。證據不足時畫面保留中性圖示。

## 同一批 KITTI 影格

起點是 `54f37f7`。六段錄影共 177 張原始彩色影格，同一批影格、相機內外參、車速與角速度分別送入兩版。標註只用於計分。200 筆是同一物件可重複出現的觀測。物件必須符合三個條件才算成功：偵測框與標註框的 IoU 至少 0.4、車種或行人分類正確、原生輸出箭頭與標註橫向同號且夾角在 45 度以內。保留原評測將 Van 映射為汽車的規則，廂型車子分類另計。[KITTI Tracking](https://www.cvlibs.net/datasets/kitti/eval_tracking.php)

| 原取樣間隔 0.3 秒 | 舊版開發電腦 | 舊版 C4 | 新版 C4，Nano 416 | 新版高解析模型，S 640¹ |
| --- | ---: | ---: | ---: | ---: |
| 全部橫穿觀測 | 12/200 | 14/200 | 60/200 | 72/200 |
| 汽車，由左往右 | 3/25 | 3/25 | 12/25 | 15/25 |
| 汽車，由右往左 | 0/17 | 0/17 | 1/17 | 5/17 |
| 行人，由左往右 | 3/63 | 3/63 | 24/63 | 19/63 |
| 行人，由右往左 | 6/65 | 8/65 | 17/65 | 18/65 |

¹ 高解析模型的端到端方向數據來自開發電腦。RTX 5080 另用 tinygrad GPU 圖執行同一批 177 張影格，逐框與 ONNX CPU 參考比較，784 筆偵測的類別與順序一致。這台 C4 完成 gfx1200 交叉編譯。實體 RX 9060 留在車上，本次沒有量到該卡的推理速度。當 lat2v 擔任主模型時，C4 採用 Nano 416 顯示物件。[Chestnut 後端及測量條件](FRONT_OCCUPANCY.zh-TW.md)

在 C4 的 200 筆裡另有 59 筆漏檢、13 筆錯分類、32 筆只能在影像中辨識、36 筆方向未確認。S 640 有 25 筆漏檢、13 筆錯分類、41 筆僅影像、49 筆方向未確認。兩個新版在這 200 筆中均未畫出超出方向容許角的橫穿箭頭。相同資料稀疏到每 0.6 秒一次，交錯分兩組重跑，使每筆觀測仍各計一次。開發電腦舊版為 13/200，新版 Nano 44/200、S 57/200。另保留的 68 張影格中有 17 筆橫穿，0.3 秒時從 0 提高到兩個新版各 7 筆，0.6 秒時各 1 筆。原批和保留批中的 126 與 49 筆靜止對照均無誤亮箭頭。其他非橫穿的移動樣本仍可出現角度誤差。

## 實拍機車

KITTI 原批沒有可計為機車的橫穿標註。補測使用 Argoverse 2 前鏡頭 `ring_front_center`，從三維 MOTORCYCLE 車軌與車身姿態選出左右移動的時段。原圖、鏡頭校正及自車動態用於推理；車軌編號、三維框與答案只用來選段及事後比對。12 個有可見目標的時段涵蓋 9 段錄影、11 條車軌，共 74 筆可計分觀測。每段保留暖機影格。檢測框須與可見的標註三維框投影 IoU ≥ 0.4，並通過相同的 45 度方向門檻。[Argoverse 2 Sensor Dataset](https://argoverse.github.io/user-guide/datasets/sensor.html)

| 原圖回放 | 左往右，50 筆 | 右往左，24 筆 |
| --- | ---: | ---: |
| 舊版 C4，0.2 秒 | 0 | 0 |
| 新版 C4，Nano，0.2 秒 | 18 | 4 |
| 新版開發電腦，Nano，0.2 秒 | 17 | 4 |
| 新版開發電腦，S，0.2 秒 | 24 | 4 |
| 新版 C4 及開發電腦，Nano，0.6 秒 | 14 | 1 |
| 新版開發電腦，S，0.6 秒 | 15 | 3 |

表中間隔是錄影曝光的取樣間隔。車機上兩顆鏡頭的更新頻率取決於當時的推理耗時。在兩個取樣間隔，兩個新版均有左右方向正確的機車案例。0.6 秒採三個獨立相位，維持原來的 74 筆分母。右往左的小型機車仍大量漏檢。這是指定錄影的回放，不代表一般道路的辨識率。停車重播會受 CPU 架構、影像解碼和實際取得影格間隔影響。

## 重跑

KITTI 使用官方 Tracking 訓練集左相機影像、標註、OXTS 與校正 ZIP。要重現起點，把計分器及其清單複製到工作樹以外，以舊版工作樹作為 Python 匯入路徑，KITTI 選 `--detector legacy`，機車選 `--model efficientdet`。新版則使用新版工作樹和對應權重。`--phases 2` 以 0.6 秒節奏重播。`--cohort independent` 使用保留片段。[影格清單](../tools/carrot_mapping/scene_motion_frames.json) · [KITTI 計分器](../tools/carrot_mapping/evaluate_scene_motion.py)

```sh
python -m tools.carrot_mapping.evaluate_scene_motion --detector nano --images /datasets/kitti/training/image_02 --labels /datasets/kitti/labels.zip --oxts /datasets/kitti/oxts.zip --calib /datasets/kitti/calib.zip
```

機車回放工具另需 PyArrow 讀取官方 Feather 檔。資料根目錄下為 `train/<log>/`，各段要有相機校正、車身姿態、三維標註及前鏡頭原圖。`--model quality` 使用高解析 ONNX 參考，`--stride 3` 檢查較慢的取樣。`--json` 可另存每筆結果、投影位置與角度供比對。[錄影片段清單](../tools/scene_motion/av2_motorcycle_clips.csv) · [機車回放工具](../tools/scene_motion/replay_av2_motorcycles.py)

```sh
python -m tools.scene_motion.replay_av2_motorcycles /datasets/av2/sensor --model nano
```

同批廂型車以每條車軌固定抽一幀計分，另列誤判為廂型的汽車或卡車。[廂型車資料與評測](../tools/scene_van/README.md)

