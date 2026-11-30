# 動態 3D 的廂型車辨識

原生動態 3D 使用前方窄角和廣角鏡頭定位物件。YOLOX 先找出汽車、卡車或巴士，再從同次曝光的原始 NV12 影像裁出車身，交給 MobileNetV4-Medium 辨認廂型外觀。車身輪廓不足以判定載人或載貨用途。辨識結果只用於畫面顯示。

## 同一批道路影格的改善前後

取 KITTI 的 277 張相同左鏡頭影格，44 輛廂型車、230 輛汽車、10 輛卡車各抽一張。各版本使用相同影格與標註，物件框與標註框的交集占聯集至少 0.5 才計入。表內的誤判分母包括所有抽到的汽車與卡車。

| 版本與評測方式 | 廂型車辨對 | 汽車／卡車誤判為廂型車 |
| --- | ---: | ---: |
| 舊版 `54f37f7`，原有 EfficientDet＋MobileNetV3 流程 | 1 / 44 | 0 / 240 |
| 新版 Nano 416，停車 C4，實際非同步 LiteRT 與畫面讀取 | **11 / 44** | **2 / 240** |
| 新版 Nano 416，把每個合格裁切都跑完 | 12 / 44 | 3 / 240 |
| 新版 YOLOX-S 640，桌機執行相同圖、非同步 LiteRT 與畫面讀取 | 18 / 44 | 2 / 240 |
| 新版 YOLOX-S 640，把每個合格裁切都跑完 | 19 / 44 | 2 / 240 |

C4 這次在本機執行 Nano，讀取頻率與原生畫面相同，每 100 ms 一次。11 筆正確顯示依標註寬度分為小於 120 像素 2/14、120 至 239 像素 2/17、至少 240 像素 7/13。把同一批影格中所有合格的重複出現都計入時，舊版是 1/76 筆廂型車、1/689 筆誤判，新版 C4 LiteRT 是 13/76、11/689。小型、遮擋的車身仍常漏判。數字來自一次實機排程與畫面讀取，曝光和讀取時機會影響是否看得到。

實機當時未接 RX 9060。S 640 的 19 筆衡量固定輸入和完整裁切的辨識能力。實際播放還受鏡頭更新、物件數量、CPU 排程與曝光到期時間影響。上述道路資料只有左鏡頭。程式另測雙鏡頭同步去重、互相遮擋、相同影格編號但不同曝光、休眠和到期。[KITTI tracking](https://www.cvlibs.net/datasets/kitti/eval_tracking.php)

## 原生顯示流程

- 每個鏡頭輪流挑選最多三個候選。原始 NV12 副本至多 5 MiB。可見寬度至少 48 像素、高度至少 24 像素，框接近左右邊緣時最多允許 10% 水平裁切；上下裁切、中心受其他物件嚴重遮蔽時沿用原類別。
- 子分類器輸出 Bus、Car、Truck、Van 四類。一般汽車／卡車候選的 Van 門檻為 0.60。原始類別是巴士或逼近水平邊緣時需要 0.90。兩個門檻是模型分數。額外 128 張獨立 COCO 巴士裁切中，1 張被誤標為廂型車。
- 全景偵測完成即發布原始物件。子分類只有一個背景工作執行緒，每個鏡頭最多留一份待處理曝光。較新的同鏡影格會取代等待中的舊影格。窄角與廣角可輪流處理，不用等子分類才能繪製下一個畫面。
- 背景程序原子寫入 tmpfs 上的分類結果。原生畫面以鏡頭、frame ID、開機時間軸與單調時間軸的曝光結束時刻四者逐一比對，目前仍顯示的物件才能更新車種。兩種時鐘都必須在 0.65 秒內。更新沿用原位置與方向；位置不明時只更新影像類別計數，兩鏡有多個可能配對時保持原樣。
- 車機優先使用兩個 CPU 執行緒的 LiteRT。C4 熱機量測單一裁切的中位數約 63 ms，p90 約 79 ms；相同圖的單執行緒 ONNX Runtime 中位數約 122 ms。缺少 LiteRT 的平台可讀取同一組權重的 ONNX 檔。在 C4 以相同非同步程序測 ONNX，當次也顯示 11/44，2/240 誤判。

## 訓練與獨立評估

使用 Apache-2.0 的 MobileNetV4-Medium 預訓練權重，保留卷積特徵，加上平均池化、L2 正規化及四類線性分類器。原有 Open Images 包含 768 筆訓練和 192 筆保留裁切。再加入 1,653 張有署名的 Open Images 照片，優先納入多車、小車身、部分遮擋與公交車輛，1,325 張用來訓練、328 張用來校準。固定輸出門檻時比較了這兩組保留照片的誤判。KITTI 與額外 192 張 Open Images 照片均未用於訓練。來源、影像 ID、授權與裁切雜湊可逐張核對。[上游預訓練權重](https://huggingface.co/timm/mobilenetv4_conv_medium.e500_r256_in1k/tree/ad66898c045c1b5223ea3f2c0830b74cf2e75bac) · [原始清單](open_images.csv) · [交通場景與巴士](open_images_traffic.csv) · [獨立照片清單](open_images_external.csv)

額外 192 張照片包含 64 張廂型車與 128 張汽車／卡車。舊版辨對 33/64、誤判 4/128，新版 LiteRT 辨對 52/64、誤判 6/128；ONNX 對應為 52/64、5/128。原有 192 筆保留裁切以 LiteRT 辨對 50/62、誤判 2/130。量化轉換會使少量靠近門檻的結果改變。

## 重現

```sh
python tools/scene_van/train.py /path/to/cache --output /tmp/body_type.onnx
python tools/scene_van/export_litert.py /tmp/body_type.onnx /tmp/body_type.tflite
python -m tools.scene_van.evaluate --open-images-cache /path/to/cache
python -m tools.scene_van.evaluate --detector quality --kitti-labels data_tracking_label_2.zip --kitti-images training/image_02
python -m tools.scene_van.replay --detector nano --labels data_tracking_label_2.zip --calibration data_tracking_calib.zip --images training/image_02
```

`evaluate` 可比較每個合格裁切以及同步計時上限；`replay` 使用原生鏡頭分類、位置投影、合併與相同的非同步顯示規則，預設每 250 ms 送入一張抽選的影格，每 100 ms 讀一次。道路影像、原圖、訓練快取和中間模型都留在使用者提供的資料夾。

ONNX 檔 7,916,191 bytes，SHA-256 為 `413bd15134e6379b32f084783fd8afd37cddbe388f509ad441b4346f2f5b3967`。訓練使用 Python 3.12.16、torch 2.8.0 CPU、timm 1.0.24、Pillow 13.0.0、NumPy 2.5.5、scikit-learn 1.9.1、ONNX 1.19.1、ONNX Runtime 1.23.2。相同環境兩次訓練的 SHA-256 一致。每類使用 48 張訓練裁切校準 INT8 卷積。LiteRT 檔 8,118,416 bytes，SHA-256 為 `bbbb34dabf2dbeeb0b3bbd3da71766ccee6d419ebf8e2abf231c82e4bdec5126`。離線轉換使用 Python 3.14、ai-edge-litert 2.4.1、ONNX 1.23.2、ONNX Runtime 1.32.0、flatbuffers 25.12.19、NumPy 2.4.3，可重建相同雜湊。

兩份模型保留 Apache-2.0 授權。Open Images 攝影作品依個別署名採 CC BY 2.0，框標註依 CC BY 4.0。專案只提供裁切資訊與重建程式。[權重授權](../../openpilot/selfdrive/ui/models/van/LICENSE) · [來源及修改](../../openpilot/selfdrive/ui/models/van/NOTICE) · [Open Images 授權](https://storage.googleapis.com/openimages/web/index.html)
