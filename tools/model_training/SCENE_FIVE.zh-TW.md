# 五類 YOLOX-Tiny 辨識研究

這個模型在 416×416 影像上預測 vehicle、pedestrian、tl_red、tl_yellow 和 tl_green。前兩類沿用 BDD100K 的標註，vehicle 合併轎車、卡車、公車、列車、自行車與機車等載具，pedestrian 採 person；rider 有獨立標籤。三種號誌顏色全數取自人工標註的 trafficLightColor。有任何燈號缺色、熄滅、缺框或框無效的影格會被排除。[BDD100K 資料格式](https://github.com/bdd100k/bdd100k/blob/master/doc/source/format.rst) · [資料授權](https://github.com/bdd100k/bdd100k/blob/master/doc/source/license.rst)

## 重現訓練

使用 [YOLOX 0.3.0](https://github.com/Megvii-BaseDetection/YOLOX/tree/419778480ab6ec0590e5d3831b3afb3b46ab2aa3) 與官方 yolox_tiny.pth。訓練程式會核對權重 SHA-256。工作站使用 PyTorch 2.10、torchvision 0.25、ONNX、OpenCV、NumPy、requests、loguru 和 thop。下列命令在儲存庫根目錄執行，資料、權重與量測輸出放在 Git 忽略的 `.analysis/scene-five/`。

```sh
work=.analysis/scene-five
python -m tools.model_training.prepare_scene_five --output "$work/bdd" --train-images 256
python -m tools.model_training.train_scene_five --data "$work/bdd" --upstream "$work/YOLOX" --weights "$work/yolox_tiny.pth" --out "$work/run1" --epochs 8 --batch 8
python -m tools.model_training.prepare_scene_five --restore-manifests "$work/private-splits/expanded" --output "$work/bdd-expanded"
python -m tools.model_training.train_scene_five --data "$work/bdd-expanded" --upstream "$work/YOLOX" --weights "$work/yolox_tiny.pth" --refine-from "$work/run1/five-tiny.pth" --out "$work/run2" --epochs 12 --batch 8
python -m tools.model_training.scene_five_calibration --data "$work/bdd-expanded" --output "$work/calibration" --count 64
```

第二輪使用同一資料版本的 491 張訓練圖片，新增 235 個與原訓練、驗證集都不重疊的影片前綴。第二輪的資料目錄包含 train.json、val.json、train/ 和 val/；兩份 JSON 和影像 SHA-256 決定實際分割。固定 85 張驗證的 val.json SHA-256 為 `198146a0a618180a82e4a3e29e55ba4818173ea926924914ee1d03442c0914d1`。第一輪凍結特徵擷取層，第二輪用完整影像及圍繞已標註號誌的裁切，共同微調骨幹和偵測頭；裁切保留所有相交物件的可見框。兩輪都不以驗證集更新參數。[固定資料版本](https://huggingface.co/datasets/dronefreak/BDD100K/tree/876b2f5143fad994de9253480464d1cc115109d6)

## 對照精度和硬體

ONNX 輸入 images 為 NCHW、float32 BGR，使用原始 0–255 像素值，等比例靠左上縮放，空白補 114。輸出 raw_heads 為 1×3549×10，各列是座標偏移、objectness 及五類分數。export.json 記錄類別順序、形狀、訓練資料及權重雜湊。

```sh
# 工作站產生校正用圖
work=.analysis/scene-five
python -m tools.model_training.quantize_scene_five augment --model "$work/run2/five-tiny.onnx" --out "$work/run2/activation.onnx"
# 停妥的 C3X 或 C4，以內建 CPU 跑相同驗證集和 train-only 校正影像
python -m tools.model_training.evaluate_scene_five --data "$work/bdd-expanded" --model "$work/run2/five-tiny.onnx" --metadata "$work/run2/export.json" --output "$work/fp32-metrics.json"
python -m tools.model_training.quantize_scene_five collect --augmented "$work/run2/activation.onnx" --raw-folder "$work/calibration" --metadata "$work/run2/export.json" --out "$work/ranges.json"
# 工作站用上述實測範圍量化
python -m tools.model_training.quantize_scene_five finish --model "$work/run2/five-tiny.onnx" --ranges "$work/ranges.json" --metadata "$work/run2/export.json" --out "$work/run2/five-int8.onnx"
# 回到相同停車裝置上
python -m tools.model_training.evaluate_scene_five --data "$work/bdd-expanded" --model "$work/run2/five-int8.onnx" --metadata "$work/run2/five-int8.json" --output "$work/int8-metrics.json"
```

每類 TP、FP、FN 和召回以 IoU ≥ 0.50、分數 ≥ 0.25 計。AP50 使用候選分數 ≥ 0.01 與 NMS 0.45。85 張刻意保留各色號誌，不能當作台灣道路整體辨識率。延遲是 ORT 推理呼叫，排除首次；記憶體為該程序的 RSS 高水位。ONNX 的 INT8 QDQ 模型量化卷積，保留浮點輸入輸出；DLC 的轉換、量化與目標 DSP 的實際可執行性另外驗證。[雙任務 Hexagon 回放](../carrot_mapping/HEXAGON_SCENE_REPLAY.md)
