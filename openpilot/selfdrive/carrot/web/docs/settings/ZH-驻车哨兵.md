<!-- CARROT:GENERATED schema="1" locale="zh" group="SYS_CAMERA" param="FormosaLinkSentry" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 驻车哨兵

**菜单:** 系统 \> 摄像头

---

<!-- CARROT:SETTING:BEGIN FormosaLinkSentry -->
<a id="FormosaLinkSentry"></a>

## 驻车哨兵

`FormosaLinkSentry`

熄火驻车时，用广角与车内镜头侦测近处动静，并把 10 秒画面传到你的 FormosaLink 账户并通知。需已配对 FormosaLink 并有持续供电（例如 comma power），会使用车辆电瓶。电压过低时暂停。到达驻车自动关机时间后设备仍会关机。

<!-- CARROT:AUTO:BEGIN FormosaLinkSentry -->
<!-- CARROT:AUTO:SOURCE facts="a054a8e83f40ce12739bbdff552f8171c3952dec23e5736dad3e445694cc6bcf" semantic="3a7c2a6db9e7e6889bb68bb8fff3c5ce59ad8871867abbd9ad0a02587d5beaf1" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 选择
- **默认值:** 0 关闭 (`0`)
- **范围:** 0 关闭 (`0`) ~ 3 灵敏 (`3`)
- **步长:** `1`
- **选项:** `0` 0 关闭, `1` 1 仅非常靠近, `2` 2 标准, `3` 3 灵敏
- **菜单:** 系统 \> 摄像头
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END FormosaLinkSentry -->

<!-- CARROT:MANUAL:BEGIN FormosaLinkSentry -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END FormosaLinkSentry -->

<!-- CARROT:SETTING:END FormosaLinkSentry -->
