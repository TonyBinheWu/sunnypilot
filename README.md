<p align="center"><img src="docs/readme/hero.jpg" alt="Formosa 座艙：車上螢幕的地圖與駕駛畫面，以及手機上的設定"></p>

<h1 align="center">FormosaPilot · carrot-wip</h1>

<p align="center">給 comma C3／C3X／C4 的繁體中文駕駛輔助分支，搭配 Android 座艙 APP 使用</p>

<p align="center">
<a href="https://github.com/TonyBinheWu/sunnypilot/releases/download/carrot-cockpit-tw-v0.9.3/CarrotCockpit-TW-0.9.3.apk"><b>下載座艙 APP 0.9.3</b></a>　·　<a href="#安裝車機">安裝車機</a>　·　<a href="tools/carrot_android/COCKPIT.md">座艙操作手冊</a>　·　<a href="docs/FEATURES.zh-TW.md">功能細節</a>
</p>

> [!IMPORTANT]
> 這是駕駛輔助軟體，不是自動駕駛。駕駛須全程注視道路，隨時準備接管。`carrot-wip` 是持續更新的開發分支，更新後請先在能立即接管的環境確認。

## 這個分支有什麼

| | |
|---|---|
| **駕駛輔助** | 以 [openpilot](https://github.com/commaai/openpilot) 與 [CarrotPilot](https://github.com/ajouatom/openpilot/tree/carrot-wip) 為基礎，開發與實測以現代、起亞、Genesis 為主 |
| **小模型彎道減速** | SCC-V 看鏡頭畫面，SCC-M 看路線或離線地圖，在彎道前提前減速 |
| **離線導航** | OpenStreetMap 地圖、地址搜尋與路線規劃都在車機內完成，不需要帳號或金鑰 |
| **立體駕駛畫面** | 顯示車道、行駛路徑與周圍車輛，低速時標出停車格與空位 |
| **繁體中文** | 車機、網頁、APP 與設定說明都有繁體中文 |
| **Formosa 座艙** | 手機、平板、車用盒子與 Android Auto 共用一個 APK |

## 三步驟開始

1. **[安裝車機](#安裝車機)**　在 C3、C3X 或 C4 輸入安裝網址，完成後重新啟動。
2. **[安裝座艙 APP](#下載)**　在 Android 8.0 以上的裝置下載並安裝 APK。
3. **連到同一個網路**　讓車機與 Android 裝置使用同一個 Wi-Fi 或熱點。開啟「Formosa 座艙」，只找到一台車機時會自動連線。

## Formosa 座艙

### 駕駛畫面

![左：道路上的車道、行駛路徑與周圍車輛。右：停車場的車格、停放方向與空位](docs/readme/drive.jpg)

首頁是全畫面地圖，可切換駕駛視覺、鏡頭實況、音樂與行程。進停車場放慢車速後，畫面會標出停車格，藍色「P」是沒有辨識到車輛的空位。

### 所有設定都在 APP 裡

![四個手機畫面：全部設定、SCC-V 與 SCC-M、座艙畫面、單項調整](docs/readme/settings.jpg)

從下方的「設定」進入，不必再開網頁。

| 頁面 | 可以做什麼 |
|---|---|
| **離線地圖與彎道減速** | 開關 SCC-V、SCC-M，下載離線地圖與導航資料 |
| **座艙畫面** | 版面、首頁卡片、下方按鈕、主題色、語音、實況與單位 |
| **車機螢幕** | 切換駕駛畫面與日夜配色 |
| **駕駛模型** | 選擇小模型、大模型與優先順序，熄火後才能更換 |
| **駕駛與車輛** | 車機的駕駛、車輛、顯示與系統設定，可搜尋，附說明與預設值 |
| **車機維護** | 更新軟體、重新啟動、關機、校正與恢復預設值，停妥排入 P 檔才能使用 |

SCC-V 與 SCC-M 只在車機內建的小模型駕駛時作用，外接 GPU 的大模型不使用。兩項預設關閉，開啟後下次行程生效。

設定檔備份還原、行車記錄與終端機等進階工具仍在 [Carrot Web](docs/CARROT_MOBILE.zh-TW.md)。

### 同一個 APK，四種裝置

![左：Android Auto 車上螢幕的設定。右：平板與橫向的左右兩欄設定](docs/readme/screens.jpg)

| 裝置 | 使用方式 |
|---|---|
| **手機、平板** | 從桌面開啟，橫向時設定分成左右兩欄 |
| **Android 車用盒子** | 直接安裝同一個 APK，不需要 Android Auto |
| **Android Auto** | 連接手機後，從車上螢幕的應用程式清單開啟「Formosa 座艙」 |

> [!WARNING]
> Google 規定這類 Android Auto App 要從 Google Play 等受信任來源安裝，才會出現在實車上。目前只提供 APK 下載，因此多數車輛的 Android Auto 清單可能看不到座艙。手機、平板與車用盒子不受影響。[Android Auto 詳細說明](tools/carrot_android/COCKPIT.md#android-auto)

*圖片使用示範資料。地圖資料 © OpenStreetMap 貢獻者。座艙 0.9.0 已在 Galaxy A14 與電腦上的 Android Auto 模擬車機測試，尚未完成實車與車用盒子驗證。*

## 下載

| APP | 適合 | 下載 |
|---|---|---|
| **Formosa 座艙 0.9.3** | 當作車上螢幕，或在手機、平板上看車況、導航與改設定 | **[下載 APK](https://github.com/TonyBinheWu/sunnypilot/releases/download/carrot-cockpit-tw-v0.9.3/CarrotCockpit-TW-0.9.3.apk)** · [SHA-256](https://github.com/TonyBinheWu/sunnypilot/releases/download/carrot-cockpit-tw-v0.9.3/SHA256SUMS.txt) · [發行頁](https://github.com/TonyBinheWu/sunnypilot/releases/tag/carrot-cockpit-tw-v0.9.3) |
| **FormosaLink 1.0.1** | 不在車上時，用手機看車況、停車監看與改設定 | **[下載 APK](https://github.com/TonyBinheWu/sunnypilot/releases/download/formosalink-tw-v1.0.1/FormosaLink-1.0.1.apk)** · [SHA-256](https://github.com/TonyBinheWu/sunnypilot/releases/download/formosalink-tw-v1.0.1/SHA256SUMS.txt) · [發行頁](https://github.com/TonyBinheWu/sunnypilot/releases/tag/formosalink-tw-v1.0.1) |
| **CarrotAssist 繁中 0.2.20** | 需要用中文語音操作 | **[下載 APK](https://github.com/TonyBinheWu/sunnypilot/releases/download/carrot-assist-tw-v0.2.20/CarrotAssist-TW-0.2.20.apk)** · [SHA-256](https://github.com/TonyBinheWu/sunnypilot/releases/download/carrot-assist-tw-v0.2.20/SHA256SUMS.txt) · [發行頁](https://github.com/TonyBinheWu/sunnypilot/releases/tag/carrot-assist-tw-v0.2.20) |

三個 APP 都需要 Android 8.0 以上，可以同時安裝。舊版座艙直接覆蓋安裝，設定會保留。之後有新版時，座艙會在停車時詢問是否更新。

FormosaLink 用 GitHub 帳號登入，並在車機顯示的 QR Code 完成綁定。停車監看須停車熄火並安裝 comma power；新版本需自行下載安裝。目前尚未在實體手機上驗證。

**先更新車機，再安裝 APP。** 原生設定需要新版車機程式；沒有更新車機時，部分項目會提示先更新。

iPhone 與電腦請用瀏覽器開啟 `http://車機IP:7000`。

## 安裝車機

在 C3、C3X 或 C4 的「自訂軟體安裝網址」輸入：

```text
https://is.gd/tonyc4
```

C3X 或 C4 若顯示 `download failed`（常見於系統 20.2 以上、新機或重置過的車機），請改輸入：

```text
https://is.gd/tonyc4new
```

第一個網址會依機型和系統版本選擇合適的安裝檔。安裝期間請保持供電與網路，首次啟動可能要先更新系統並編譯。

已經安裝本分支時，在座艙的「設定 → 車機維護」安裝更新，或在車機上更新，完成後重新啟動。

[備用網址、安裝失敗與復原方式](docs/FEATURES.zh-TW.md#安裝與發行策略)

## 支援的車輛

| 品牌 | 範圍 |
|---|---|
| 現代、起亞、Genesis | 主要開發與實測對象 |
| Toyota、Lexus | 提供全部功能，需由車輛自動辨識 |
| 其他品牌 | 只有基本的車道置中與跟車，請自行確認相容性 |

同一車款也可能因年份、線束、ECU 或 ADAS 配備不同而無法使用。安裝前請先看[線束與縱向控制](docs/FEATURES.zh-TW.md#hyundai現代kia起亞genesis-線束與縱向控制)。

## 說明文件

| 想了解 | 文件 |
|---|---|
| 座艙操作與排除問題 | [座艙操作手冊](tools/carrot_android/COCKPIT.md) |
| 手機網頁與語音指令 | [手機操作指南](docs/CARROT_MOBILE.zh-TW.md) |
| 導航與離線地圖 | [離線導航指南](docs/NAVIGATION_OSM.zh-TW.md) |
| 小模型、大模型與駕駛畫面 | [駕駛模型說明](docs/SUNNYPILOT_MODELS_AND_SCENE.zh-TW.md) |
| FormosaPilot 1.0 速度規劃與速限牌 | [設定、限制與驗證紀錄](docs/FORMOSAPILOT_1_0.zh-TW.md) |
| 遠端網頁與鏡頭監看 | [FormosaLink](formosalink/docs/CARROT_REMOTE.md) |
| Jetson、自我診斷、舊版說明 | [功能與維護細節](docs/FEATURES.zh-TW.md) |
| 每一項設定的意思 | [設定 Wiki](https://github.com/TonyBinheWu/sunnypilot/wiki) |

## 安全、法律與授權

- 導航箭頭、盲點、空位與警示只供參考，請以實際道路、標誌與車輛警示為準。
- 安裝或修改車輛軟體可能受當地法規、檢驗與保險條款限制，請自行確認。[法律聲明](docs/FEATURES.zh-TW.md#法律聲明)
- 本專案不是 comma.ai 的發行版，也未獲其審查或背書，安全策略與官方 openpilot 不同。[差異說明](docs/FEATURES.zh-TW.md#與-upstream-openpilot-的差異)
- openpilot 以 MIT License 釋出，部分元件適用其他授權，見 [LICENSE](LICENSE) 與[展示車型授權](openpilot/selfdrive/carrot/web/assets/showroom/CREDITS.md)。
