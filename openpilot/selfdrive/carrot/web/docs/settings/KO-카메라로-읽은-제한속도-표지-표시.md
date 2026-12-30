<!-- CARROT:GENERATED schema="1" locale="ko" group="DISP_SCREEN" param="ShowCameraSpeedSign" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 카메라로 읽은 제한속도 표지 표시

**메뉴:** 화면 표시 \> 정보 표시

---

<!-- CARROT:SETTING:BEGIN ShowCameraSpeedSign -->
<a id="ShowCameraSpeedSign"></a>

## 카메라로 읽은 제한속도 표지 표시

`ShowCameraSpeedSign`

C3X/C4 전방 카메라가 여러 번 같은 값으로 읽은 제한속도 표지를 주행화면과 콕핏에 표시합니다. 미터법 전용이며 다음 주행부터 적용됩니다. 표시만 하고 속도는 바꾸지 않습니다. 잘못 읽을 수 있으니 실제 표지를 따르세요.

<!-- CARROT:AUTO:BEGIN ShowCameraSpeedSign -->
<!-- CARROT:AUTO:SOURCE facts="90bfcd3435cc6d46be0cbdf9080ad46ddd3d681982ecc595eb6aa1ed1b436ddb" semantic="f74ad8b2086920bba1992f362c40583d11b3c5d958596ebcff1ecc8fe88585a8" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `0`
- **범위:** `0` ~ `1`
- **메뉴:** 화면 표시 \> 정보 표시
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END ShowCameraSpeedSign -->

<!-- CARROT:MANUAL:BEGIN ShowCameraSpeedSign -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END ShowCameraSpeedSign -->

<!-- CARROT:SETTING:END ShowCameraSpeedSign -->
