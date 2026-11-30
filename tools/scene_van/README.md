# 動態 3D 的廂型車外觀

原生 ROAD 與 WIDE_ROAD 辨識先使用 EfficientDet。只有汽車或卡車的完整影像框能進入 MobileNetV3-Small，Van 分數達 0.90 才顯示「廂型車」。這個類別描述車身輪廓，無法區分載人、營業或運貨用途。行人、機車、一般障礙物和占用格使用各自的來源。

## 車機執行

- 子分類器讀取跟基礎偵測同一鏡頭、frame ID 和 EOF 的自有 NV12 副本。有候選時才擷取來源解析度的區域轉色。每幀副本上限 5 MiB，未通過邊界 1%、可見 48×24 像素、與其他偵測框重疊面積小於等於本框 25% 的候選沿用原類別。
- ORT 使用一個 CPU 執行緒。每鏡每幀輪詢最多一個候選，等待上限 85 ms，並保留原始 EOF 後 0.60 秒的截止時間。只有一筆背景工作，冷載入或逾時的結果會丟棄，完全不綁定下一幀。
- 已定位、具有效自車運動資料且唯一匹配的同一物件，可在尚未輪到子分類時保留最近的廂型標籤最多 0.55 秒。模型回傳低分立即改回基類。時間自上次實際確認起算，位置、方向及 0.65 秒圖層期限都取自原有流程。兩鏡同時見到同一輛車時採用 ROAD 的定位。無法定位時只顯示影像類別計數。
- 這個辨識只用於動態 3D。相機、道路標線、方向、車道和加減速控制皆不讀取車身子類。

## 標註驗證

下表使用發行的 CPU ONNX 和 0.90 門檻。負例為標註汽車或卡車。道路實例數包含第一階段漏檢及尺寸或遮擋被拒的案例。

| 樣本 | 真廂型車中顯示廂型 | 負例中誤顯廂型 |
| --- | ---: | ---: |
| Open Images，依原圖 ID 保留的照片裁切 | 21 / 62 | 0 / 130 |
| Open Images，定版前完全保留的額外 192 張照片裁切 | 33 / 64 | 4 / 128 |
| KITTI 追蹤，284 條不同的序列內車軌各抽一幀，完整 NV12 與實際偵測框 | 1 / 44 | 0 / 240 |
| 同 277 幀上所有符合篩選的標註出現次數，可含重複車軌 | 1 / 76 | 1 / 689 |

額外照片中的誤判有三台標註卡車、一台標註汽車。道路每軌抽一幀時，基礎偵測與標註框 IoU ≥ 0.5 的廂型車 22 台、負例 121 台，其中分別有 13 台、85 台符合子分類條件。未升級的真廂型車會依基礎偵測顯示汽車、卡車或未偵測。門檻 0.90 為模型分數，真實辨識需考量上述漏判與誤判。

KITTI 從車載左彩色相機的 PNG 轉成 NV12，再使用原生保比例雙平面縮圖、320 letterbox、EfficientDet，以及來源像素裁切。各合格框從相同曝光獨立評分，統計不包含真車即時排程、雙鏡或控制。C4 停車以相同素材重放，在序列 0007 第 464 幀可重現真廂型車升級，在 0001 第 332 幀可重現汽車誤判。[KITTI tracking 資料與授權](https://www.cvlibs.net/datasets/kitti/eval_tracking.php)

## 模型重建

模型檔大小 3,726,925 bytes，SHA-256 為 `0f32c23c7388f49294c565a3933de42c5c7910041bd73931f9352381d1525978`。來源為 timm 的 Apache-2.0 預訓練權重，修訂 `76b303ec28c466e9df37f4745dfb7aef20ab87ae`。保留卷積特徵，換成全域平均、L2 正規化和三類線性分類器，在 160×160 RGB 上輸出依序為 Car、Truck、Van 的 softmax。圖檔內建 ImageNet 正規化及所有執行所需的權重。[上游模型卡與授權](https://huggingface.co/timm/mobilenetv3_small_100.lamb_in1k/tree/76b303ec28c466e9df37f4745dfb7aef20ab87ae)

發行環境為 Python 3.12.16、torch 2.8.0 CPU、torchvision 0.23.0、timm 1.0.24、safetensors 0.8.0、NumPy 2.5.5、scikit-learn 1.9.1、Pillow 13.0.0、ONNX 1.19.1。部署評估使用 onnxruntime 1.23.2 CPU。相同環境兩次訓練產生相同 SHA-256。下載 JPEG 的編碼器若有差異，重建工具會以裁切 SHA-256 指出來源。

```sh
python tools/scene_van/train.py /path/to/cache --output /tmp/body_type.onnx
python -m tools.scene_van.evaluate --open-images-cache /path/to/cache
python -m tools.scene_van.evaluate --kitti-labels /path/to/data_tracking_label_2.zip --kitti-images /path/to/training/image_02
```

Open Images V5 選用原圖具名的 Car、Truck、Van 邊界框。排除標記為裁切、遮蔽、群組、圖畫以及車內攝影等樣本。發行清單有 960 個裁切、949 張不同原圖。依影像 ID 分組後 768 個裁切用於訓練，192 個保留；另外 192 張獨立樣本只用於定版評估。訓練以原圖、水平翻轉、5% 內裁、低解析度與其水平翻轉共五個視角處理。L2 邏輯迴歸的 C=3 取自訓練影像 ID 分組四折比較 C=3、15、45 的 log loss。道路錄影只用於評估。原圖、裁切、研究權重與特徵快取均在使用者指定的工作目錄。[Open Images V5](https://storage.googleapis.com/openimages/web/download_v5.html) · [Open Images 資料論文](https://arxiv.org/abs/1811.00982)

## 授權與圖片作者

權重保留 Apache-2.0 授權與來源聲明。兩份 CSV 逐張列出圖片作者、作品名稱、作品及作者頁、授權和裁切座標。影像標示為 CC BY 2.0；Open Images 框標註依 CC BY 4.0，清單以原始標註抽選並改編。KITTI 依官方條款在本機驗證，專案只附重現程式。[權重授權](../../openpilot/selfdrive/ui/models/van/LICENSE) · [來源及修改](../../openpilot/selfdrive/ui/models/van/NOTICE) · [訓練與保留樣本署名](open_images.csv) · [額外測試樣本署名](open_images_external.csv) · [Open Images 授權](https://storage.googleapis.com/openimages/web/index.html)
