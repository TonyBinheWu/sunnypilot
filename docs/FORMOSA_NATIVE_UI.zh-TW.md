# FormosaPilot 車機畫面驗收

本版適用獨立候選分支的原生 UI。車機仍採用本機推論。既有瀏覽器與 Android 座艙各自維持原有介面。

## 畫面與資料

| 階段 | C4 | C3X |
| --- | --- | --- |
| 應用啟動 | 536 × 240 滿高山路動畫 | 2160 × 1080 留邊構圖 |
| 待機 | 車圖、狀態、五個常用操作 | 保留 300 px 左側欄和上方通知區 |
| 設定 | 三個大按鈕分頁，返回鍵固定 | 左側分類和右側內容並列 |
| 行車 | 保留 60 px 燈號區，視角鍵循環切換 | 左側儀表，三個視角鍵並列 |
| 關機 | 返回或滑動確認 | 取消或確認 |

* 啟動畫面沿用 build spinner 的建置、註冊和模型下載事件。沒有百分比的程序使用移動光帶。預編譯啟動可能很短，沒有新增等待，系統開機載入程式、復原畫面和斷電流程維持原樣。
* 待機依台灣時間 06 點至 18 點切換日間色，其他時間用夜色。車圖只依最近保存的 CarParams 平台代碼選取。EV6、EV9、Sorento 為示意輪廓，其他平台保留山景。這項辨識不會改動車型或控制設定。
* CPU 與 GPU 顯示各自最高有效溫度，空間顯示可用比例。網路類別與溫度來自 deviceState，無效或超過有效期以橫線顯示。模型在待機時顯示待機，啟動後只接受有效的 modelV2 動作來源。GPU 溫度指車機內建 GPU。
* 停妥並結束行車後，輕觸車圖可進入既有駕駛風格設定。C4 長按模式仍需縱向功能可用。FormosaLink 按鈕開啟既有配對頁，使用者另行要求產生 QR 碼。首頁沒有新增配對請求、寫入或串流。
* 保留已儲存的攝影機及 3D 選擇。行車中的快捷鍵僅切換視角，跟車設定與模式不新增行車中寫入途徑。C4 跟車級別取自當次行車的 selfdriveState，檔位取自當次有效的 carState，過期或無效就隱藏數值。攝影機畫面的巡航值變更時，數字下方會短暫亮起 0.5 秒。車輛、機車、燈號、導航與限速依既有觀測條件呈現。
* 關機畫面只調整確認介面，沿用原本的解除介入檢查和確認回呼。

## 桌面重現

請在已建置原生相依套件、字型和圖形環境的開發電腦上，從專案根目錄分別執行以下命令。每個裝置各用獨立程序。

```sh
BIG=0 python -m tools.dual_track.preview_native c4 .analysis/formosa-preview
BIG=1 python -m tools.dual_track.preview_native c3x .analysis/formosa-preview
python -m pytest -o addopts='' -q openpilot/selfdrive/ui/tests/test_formosa_home.py openpilot/selfdrive/ui/tests/test_driving_intent.py openpilot/selfdrive/ui/tests/test_reality_scene.py openpilot/selfdrive/ui/tests/test_c4_chase_scene.py openpilot/selfdrive/ui/tests/test_mici_settings_targets.py openpilot/selfdrive/ui/mici/tests/test_home.py
```

預覽採合成資料、示例版本號和文件專用位址。關機確認沒有接上電源回呼。行車圖只合成原生道路、儀表、駕駛監測圖示、視角及 C4 燈號圖層，省略相機、裝置診斷和即時警示。C3X 設定圖只展示顯示面板，避免啟動 Wi-Fi 管理。這些圖用於評估尺寸與版面，不提供實際辨識準確度、熱穩定性或駕駛效能證據。

## 實機驗收清單

1. 取得獨立的安裝授權後，再依候選版部署手冊核對停車狀態、來源版本、還原方式與供電。先確認 C4 和 C3X 的語言、車型、單位、視角、網路設定已記錄。
2. 靜置檢查啟動、正常首頁、通知與更新橫幅、夜色、配對返回、無網路與重新連線。確認滑動車圖不會開啟設定，長按模式不會誤觸。
3. 以隔離回放核對警示優先、無訊號、舊資料、日夜、三位數速度、英制、導航分割及視角切換。C4 的燈號欄必須完整可見。分別記錄實際幀時間與溫度。
4. 在已停車且解除介入時測試關機確認與取消。未完成實機驗收前，保留原有車機版本。
