# 台北離線預覽地圖

車燈面板的淺色與深色底圖由同一份台北地圖繪製。關閉面板後即可操作完整地圖。

`xinyi.json` 與 `tile-*.json` 保留台北市大安、信義與鄰近街區的公開道路、建築、水域、綠地及地名。資料庫依 Open Database License 1.0 提供，© OpenStreetMap contributors。原始圖磚來自 OpenFreeMap，使用 © OpenMapTiles 的圖層架構。預覽採用自製配色與 Canvas 繪圖。[OpenStreetMap 資料授權](https://www.openstreetmap.org/copyright) · [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) · [OpenFreeMap 署名](https://openfreemap.org/quick_start/) · [OpenMapTiles](https://openmaptiles.org/)

地圖擷取自 OpenFreeMap `20261122_124456_pt` 的 12 張 zoom 14 圖磚，柱號 13722–13725、列號 7013–7015。地圖保留部分圖層，簡化幾何並換算為每張圖磚 1024 單位的畫布座標。[圖磚目錄](https://tiles.openfreemap.org/planet)

預覽中的三條固定路線使用公開道路上的示例起點以及台北 101、國父紀念館、大安森林公園周邊的公開道路座標。車道幾何、轉向與示例車程由 OSRM 的 driving profile 規劃並隨地圖保存。地圖操作及模擬播放均在瀏覽器本機完成。[OSRM](https://project-osrm.org/)
