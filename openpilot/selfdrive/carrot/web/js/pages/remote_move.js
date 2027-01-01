"use strict";
// Moving the car by phone, as a card of the Hyundai settings. It is a rehearsal where the car does not move, unless the switch of the EV6 is on:
// then a held button really moves it, with the driver in the seat. From P forward and back, or forward within a cruise.
// The phone only answers that a button is held. The device decides and stops, see server/features/remote_move.py.

const REMOTE_MOVE_TEXT = {
  "zh-tw": {
    creep: {
      on: "開啟後車子真的會前進和後退", result: "上次移動", restart: "後退已打開，請熄火再發動一次才會出現。", more: "加上後退和自動換檔", live: "車子會真的移動", switch_on: "改成真的移動", switch_off: "改回演練", next: "已儲存，下次發動車子生效。",
      confirm: "開啟後，按住按鈕車子會真的前進或後退。\n\n只在封閉的平坦空地使用。人必須坐在駕駛座、繫好安全帶、腳放在煞車上方。從 P 檔移動時手離開方向盤，用巡航前進時方向盤自己握。系統不會偵測行人和矮的東西。\n\n後退還沒有在實車上驗證過。確定開啟？",
      failed: "沒有儲存，請再試一次", help: "先輸入 PIN。只在封閉的平坦空地使用。人坐在駕駛座、繫好安全帶，腳放在煞車上方。從 P 檔移動時手離開方向盤，用巡航前進時方向盤自己握。",
      engage: "踩住煞車排到 D 檔，用車上的按鈕啟動巡航。煞車先不要放", ready: "鬆開煞車，腳留在煞車上方，再按住前進", going: "車子前進中，放開就停", blind: "感應器沒開，請自己看前面", speed: "時速",
      held: "車子仍由巡航煞住。請踩煞車並關閉巡航",
      why: {need_engage: "踩住煞車排到 D 檔，按方向盤上的 SET（－）啟動巡航。煞車先不要放", auto_hold: "請先按車上的 AUTO HOLD 按鈕把它關掉。它作用時巡航啟動不了", engaged_before: "先不要放開煞車！這次是一般巡航，放開會加速。請取消巡航，踩住煞車再重新啟動", no_answer: "先不要啟動巡航，車子會照一般巡航加速。控制端沒有回應，剛改過設定的話，請把車子熄火再重新發動", released: "已放開，車子停住", lost: "斷線，車子停住", slow: "連線太慢，沒有開始", limit: "已到 10 公尺，放開再按才會繼續", fast: "速度太快，已停止", close: "前方太接近，已停止", brake: "煞車踩著。鬆開煞車後再重新按", gas: "油門踩著，已停止", gear: "請排在 D 檔", belt: "請繫好安全帶", door: "車門開著，已停止", parking_brake: "請放開手煞車", can: "車子的資料不正常，已停止", aeb: "車子的防撞煞車啟動，已停止", inactive: "巡航沒有啟動，已停止"},
      park: {ready: "鬆開煞車，手離開方向盤，按住前進或後退。車子會自己換檔，約 3 秒後才動", begin: "車子換檔中，繼續按住", forward: "車子前進中，放開就停", back: "車子後退中，放開就停", shift: "踩住煞車，自己排到 P 檔！車子沒有自己排回去", end: "車子正在停住並排回 P 檔，請先不要離開", blind: "超聲波沒開，請自己看四周", missing: "沒有回應的", why: {untested: "從 P 檔移車還沒開放，要先解決停車電腦一直送訊號的問題。前進可以改用 D 檔加 SET", not_park: "請先排到 P 檔", moving: "車子要先停住", brake: "請鬆開煞車，腳留在上方，再重新按", lamp: "請先關閉方向燈和警示燈", busy: "車子的煞車或停車功能正在使用，請稍候再試", parking: "原車自動停車在使用中", openpilot: "請先關閉巡航", gas: "油門踩著，已停止", belt: "請繫好安全帶", door: "車門開著，已停止", can: "車子的資料不正常，已停止", silent: "收不到停車電腦的訊號", fault: "方向機回報故障，請熄火再發動", hands: "請把手離開方向盤", fast: "速度太快，已停止", released: "已放開，車子停住", lost: "斷線，車子停住", limit: "已到 10 公尺，放開再按才會繼續", slow: "連線太慢，沒有開始", close: "太接近，已停止", sensors: "讀不到超聲波，不能後退", no_answer: "車子沒有回應，沒有移動。前進可以改用 D 檔加 SET", let_go: "車子收回控制，已停止", no_gear: "檔位沒有排入，已停止", no_move: "車子沒有動，已停止。請看前後有沒有擋住"}},
    },
    title: "遙控移車", rehearsal: "演練，車子不會動", help: "只在自己的網路使用，不要用公共 Wi-Fi。演練時請有人坐在車上踩住煞車。",
    network: "手機與車機同一個網路", network_no: "請連到車機的熱點或同一個 Wi-Fi，用車機的 IP 位址開啟這一頁", password_no: "車機熱點還在用公開的預設密碼。請先在車機的網路設定更改熱點密碼",
    password_unknown_no: "讀不到車機熱點的密碼設定，無法確認是否安全", awake: "車子已喚醒，靜止中", awake_no: "請先用鑰匙喚醒車子，保持靜止並關閉巡航",
    sensors: "超聲波正常", sensors_no: "讀不到超聲波。踩住煞車排到 R 檔才會開啟", unsupported_no: "這台車讀不到超聲波",
    pin: "PIN 已設定", none_no: "車子熄火時，在車機的 FormosaLink 按「移車演練」設定 PIN", blocked_no: "PIN 錯太多次，已鎖定。請在車機設定新的 PIN",
    offline: "連不上車機", checking: "檢查中…", start: "輸入 PIN 開始", enter: "輸入 6 位數 PIN", wrong: "PIN 不對，剩下次數：", erase: "刪除", back: "返回", end: "結束並上鎖",
    forward: "按住前進", reverse: "按住後退", ready: "放開或斷線就停止", go_forward: "演練：車子會前進", go_back: "演練：車子會後退", far: "距離", delay: "延遲", connecting: "連線中…",
    zones: ["左前方", "正前方", "右前方", "左後方", "正後方", "右後方"], too_close: "太接近", picture: "車子四周的超聲波", none_near: "四周沒有太接近的東西",
    reasons: {released: "已停止", lost: "斷線，已停止", slow: "連線太慢，沒有開始", close: "太接近，已停止", sensors: "讀不到超聲波，已停止", unsupported: "這台車讀不到超聲波", driving: "車子不是靜止的，已停止", limit: "已到 10 公尺，請放開再按"},
    no: {close: "太接近", sensors: "讀不到超聲波", unsupported: "不支援", driving: "車子未靜止"},
    closed: {4012: "已由另一支手機操作", 4013: "車子開動了，已結束", 4014: "網站上正有手機在操作", 0: "連線中斷，已停止"}, result: "上次演練", presses: "次", lost: "斷線",
  },
  zh: {
    creep: {
      on: "开启后车子真的会前进和后退", result: "上次移动", restart: "后退已打开，请熄火再启动一次才会出现。", more: "加上后退和自动换挡", live: "车子会真的移动", switch_on: "改成真的移动", switch_off: "改回演练", next: "已保存，下次启动车子生效。",
      confirm: "开启后，按住按钮车子会真的前进或后退。\n\n只在封闭的平坦空地使用。人必须坐在驾驶座、系好安全带、脚放在刹车上方。从 P 挡移动时手离开方向盘，用巡航前进时方向盘自己握。系统不会检测行人和矮的东西。\n\n后退还没有在实车上验证过。确定开启？",
      failed: "没有保存，请再试一次", help: "先输入 PIN。只在封闭的平坦空地使用。人坐在驾驶座、系好安全带，脚放在刹车上方。从 P 挡移动时手离开方向盘，用巡航前进时方向盘自己握。",
      engage: "踩住刹车挂到 D 挡，用车上的按钮启动巡航。刹车先不要放", ready: "松开刹车，脚留在刹车上方，再按住前进", going: "车子前进中，松开就停", blind: "传感器没开，请自己看前面", speed: "时速",
      held: "车子仍由巡航刹住。请踩刹车并关闭巡航",
      why: {need_engage: "踩住刹车挂到 D 挡，按方向盘上的 SET（－）启动巡航。刹车先不要放", auto_hold: "请先按车上的 AUTO HOLD 按钮把它关掉。它作用时巡航启动不了", engaged_before: "先不要松开刹车！这次是一般巡航，松开会加速。请取消巡航，踩住刹车再重新启动", no_answer: "先不要启动巡航，车子会按一般巡航加速。控制端没有回应，刚改过设置的话，请把车子熄火再重新启动", released: "已松开，车子停住", lost: "断线，车子停住", slow: "连接太慢，没有开始", limit: "已到 10 米，松开再按才会继续", fast: "速度太快，已停止", close: "前方太接近，已停止", brake: "刹车踩着。松开刹车后再重新按", gas: "油门踩着，已停止", gear: "请挂在 D 挡", belt: "请系好安全带", door: "车门开着，已停止", parking_brake: "请松开手刹", can: "车子的数据不正常，已停止", aeb: "车子的防撞刹车启动，已停止", inactive: "巡航没有启动，已停止"},
      park: {ready: "松开刹车，手离开方向盘，按住前进或后退。车子会自己换挡，约 3 秒后才动", begin: "车子换挡中，继续按住", forward: "车子前进中，松开就停", back: "车子后退中，松开就停", shift: "踩住刹车，自己挂到 P 挡！车子没有自己挂回去", end: "车子正在停住并挂回 P 挡，请先不要离开", blind: "超声波没开，请自己看四周", missing: "没有回应的", why: {untested: "从 P 挡移车还没开放，要先解决停车电脑一直发信号的问题。前进可以改用 D 挡加 SET", not_park: "请先挂到 P 挡", moving: "车子要先停住", brake: "请松开刹车，脚留在上方，再重新按", lamp: "请先关闭转向灯和警示灯", busy: "车子的刹车或停车功能正在使用，请稍候再试", parking: "原车自动停车在使用中", openpilot: "请先关闭巡航", gas: "油门踩着，已停止", belt: "请系好安全带", door: "车门开着，已停止", can: "车子的数据不正常，已停止", silent: "收不到停车电脑的信号", fault: "转向机报告故障，请熄火再启动", hands: "请把手离开方向盘", fast: "速度太快，已停止", released: "已松开，车子停住", lost: "断线，车子停住", limit: "已到 10 米，松开再按才会继续", slow: "连接太慢，没有开始", close: "太接近，已停止", sensors: "读不到超声波，不能后退", no_answer: "车子没有回应，没有移动。前进可以改用 D 挡加 SET", let_go: "车子收回控制，已停止", no_gear: "挡位没有挂入，已停止", no_move: "车子没有动，已停止。请看前后有没有挡住"}},
    },
    title: "遥控移车", rehearsal: "演练，车子不会动", help: "只在自己的网络使用，不要用公共 Wi-Fi。演练时请有人坐在车上踩住刹车。",
    network: "手机与车机同一个网络", network_no: "请连到车机的热点或同一个 Wi-Fi，用车机的 IP 地址打开这一页", password_no: "车机热点还在用公开的默认密码。请先在车机的网络设置更改热点密码",
    password_unknown_no: "读不到车机热点的密码设置，无法确认是否安全", awake: "车子已唤醒，静止中", awake_no: "请先用钥匙唤醒车子，保持静止并关闭巡航",
    sensors: "超声波正常", sensors_no: "读不到超声波。踩住刹车挂到 R 挡才会开启", unsupported_no: "这台车读不到超声波",
    pin: "PIN 已设置", none_no: "车子熄火时，在车机的 FormosaLink 按“移車演練”设置 PIN", blocked_no: "PIN 错太多次，已锁定。请在车机设置新的 PIN",
    offline: "连不上车机", checking: "检查中…", start: "输入 PIN 开始", enter: "输入 6 位数 PIN", wrong: "PIN 不对，剩下次数：", erase: "删除", back: "返回", end: "结束并上锁",
    forward: "按住前进", reverse: "按住后退", ready: "放开或断线就停止", go_forward: "演练：车子会前进", go_back: "演练：车子会后退", far: "距离", delay: "延迟", connecting: "连接中…",
    zones: ["左前方", "正前方", "右前方", "左后方", "正后方", "右后方"], too_close: "太接近", picture: "车子四周的超声波", none_near: "四周没有太接近的东西",
    reasons: {released: "已停止", lost: "断线，已停止", slow: "连接太慢，没有开始", close: "太接近，已停止", sensors: "读不到超声波，已停止", unsupported: "这台车读不到超声波", driving: "车子不是静止的，已停止", limit: "已到 10 米，请松开再按"},
    no: {close: "太接近", sensors: "读不到超声波", unsupported: "不支持", driving: "车子未静止"},
    closed: {4012: "已由另一部手机操作", 4013: "车子开动了，已结束", 4014: "网站上正有手机在操作", 0: "连接中断，已停止"}, result: "上次演练", presses: "次", lost: "断线",
  },
  ko: {
    creep: {
      on: "켜면 차가 실제로 전진하고 후진합니다", result: "지난 이동", restart: "후진을 켰습니다. 시동을 껐다 켜면 나타납니다.", more: "후진과 자동 변속 추가", live: "차가 실제로 움직입니다", switch_on: "실제 이동으로 전환", switch_off: "연습으로 전환", next: "저장했습니다. 다음 시동부터 적용됩니다.",
      confirm: "켜면 버튼을 누르는 동안 차가 실제로 전진하거나 후진합니다.\n\n통제된 평평한 공터에서만 사용하세요. 운전석에 앉아 안전벨트를 매고 발을 브레이크 위에 두세요. P단에서 움직일 때는 핸들에서 손을 떼고, 크루즈로 전진할 때는 직접 잡으세요. 보행자와 낮은 물체는 감지하지 못합니다.\n\n후진은 실제 차에서 아직 검증되지 않았습니다. 켤까요?",
      failed: "저장하지 못했습니다. 다시 시도하세요", help: "먼저 PIN을 입력하세요. 통제된 평평한 공터에서만 사용하세요. 운전석에 앉아 안전벨트를 매고 발을 브레이크 위에 두세요. P단에서 움직일 때는 핸들에서 손을 떼고, 크루즈로 전진할 때는 직접 잡으세요.",
      engage: "브레이크를 밟고 D단으로 바꾼 뒤 차의 버튼으로 크루즈를 켜세요. 아직 브레이크를 떼지 마세요", ready: "브레이크에서 발을 떼되 위에 두고, 전진 버튼을 누르세요", going: "전진 중. 손을 떼면 멈춥니다", blind: "센서가 꺼져 있습니다. 앞을 직접 보세요", speed: "속도",
      held: "크루즈가 아직 차를 잡고 있습니다. 브레이크를 밟고 크루즈를 끄세요",
      why: {need_engage: "브레이크를 밟고 D단으로 바꾼 뒤 핸들의 SET(－) 버튼으로 크루즈를 켜세요. 아직 브레이크를 떼지 마세요", auto_hold: "먼저 차의 AUTO HOLD 버튼을 눌러 끄세요. 작동 중에는 크루즈를 켤 수 없습니다", engaged_before: "브레이크를 떼지 마세요! 일반 크루즈라서 떼면 가속합니다. 크루즈를 끄고 브레이크를 밟은 채 다시 켜세요", no_answer: "크루즈를 켜지 마세요. 일반 크루즈로 가속합니다. 제어 쪽 응답이 없습니다. 설정을 방금 바꿨다면 시동을 껐다 켜세요", released: "손을 떼어 멈췄습니다", lost: "연결이 끊겨 멈췄습니다", slow: "연결이 느려 시작하지 않았습니다", limit: "10 m에 도달했습니다. 손을 떼고 다시 누르세요", fast: "너무 빨라 멈췄습니다", close: "앞이 너무 가까워 멈췄습니다", brake: "브레이크가 밟혀 있습니다. 발을 떼고 다시 누르세요", gas: "가속 페달이 밟혀 멈췄습니다", gear: "D단으로 바꾸세요", belt: "안전벨트를 매세요", door: "문이 열려 멈췄습니다", parking_brake: "주차 브레이크를 푸세요", can: "차의 데이터가 이상해 멈췄습니다", aeb: "차의 충돌 방지 브레이크가 작동해 멈췄습니다", inactive: "크루즈가 꺼져 멈췄습니다"},
      park: {ready: "브레이크와 핸들에서 손발을 떼고 전진 또는 후진을 누르고 계세요. 차가 스스로 변속하고 약 3초 뒤에 움직입니다", begin: "변속 중입니다. 계속 누르세요", forward: "전진 중. 손을 떼면 멈춥니다", back: "후진 중. 손을 떼면 멈춥니다", shift: "브레이크를 밟고 직접 P단으로 바꾸세요! 차가 스스로 돌아가지 않았습니다", end: "차가 멈추고 P단으로 돌아가는 중입니다. 아직 내리지 마세요", blind: "센서가 꺼져 있습니다. 주변을 직접 보세요", missing: "응답 없음", why: {untested: "P단에서 움직이기는 아직 열리지 않았습니다. 주차 컴퓨터가 계속 신호를 보내는 문제를 먼저 해결해야 합니다. 전진은 D단과 SET으로 할 수 있습니다", not_park: "먼저 P단으로 바꾸세요", moving: "차가 멈춰 있어야 합니다", brake: "브레이크에서 발을 떼되 위에 두고 다시 누르세요", lamp: "방향지시등과 비상등을 끄세요", busy: "차의 브레이크나 주차 기능이 사용 중입니다. 잠시 후 다시 시도하세요", parking: "순정 자동 주차 사용 중", openpilot: "먼저 크루즈를 끄세요", gas: "가속 페달이 밟혀 멈췄습니다", belt: "안전벨트를 매세요", door: "문이 열려 멈췄습니다", can: "차의 데이터가 이상해 멈췄습니다", silent: "주차 컴퓨터 신호가 없습니다", fault: "조향 장치 고장입니다. 시동을 껐다 켜세요", hands: "핸들에서 손을 떼세요", fast: "너무 빨라 멈췄습니다", released: "손을 떼어 멈췄습니다", lost: "연결이 끊겨 멈췄습니다", limit: "10 m에 도달했습니다. 손을 떼고 다시 누르세요", slow: "연결이 느려 시작하지 않았습니다", close: "너무 가까워 멈췄습니다", sensors: "센서를 읽을 수 없어 후진할 수 없습니다", no_answer: "차가 응답하지 않아 움직이지 않았습니다. 전진은 D단과 SET으로 할 수 있습니다", let_go: "차가 제어를 거두어 멈췄습니다", no_gear: "변속되지 않아 멈췄습니다", no_move: "차가 움직이지 않아 멈췄습니다. 앞뒤를 확인하세요"}},
    },
    title: "원격 이동", rehearsal: "연습, 차는 움직이지 않습니다", help: "본인 네트워크에서만 사용하고 공용 Wi-Fi는 쓰지 마세요. 연습 중에는 운전석에서 브레이크를 밟고 계세요.",
    network: "휴대폰과 장치가 같은 네트워크", network_no: "장치의 핫스팟이나 같은 Wi-Fi에 연결하고 장치의 IP 주소로 이 페이지를 여세요", password_no: "장치 핫스팟이 공개된 기본 비밀번호를 쓰고 있습니다. 장치의 네트워크 설정에서 먼저 변경하세요",
    password_unknown_no: "장치 핫스팟의 비밀번호 설정을 읽을 수 없습니다", awake: "차가 켜져 있고 정지 중", awake_no: "키로 차를 먼저 깨우고, 정지 상태에서 크루즈를 끄세요",
    sensors: "초음파 센서 정상", sensors_no: "초음파 센서를 읽을 수 없습니다. 브레이크를 밟고 R단으로 바꾸면 켜집니다", unsupported_no: "이 차의 초음파 센서는 읽을 수 없습니다",
    pin: "PIN 설정됨", none_no: "시동을 끈 상태에서 장치의 FormosaLink에 있는 Move에서 PIN을 설정하세요", blocked_no: "PIN 오류가 많아 잠겼습니다. 장치에서 새 PIN을 설정하세요",
    offline: "장치에 연결할 수 없습니다", checking: "확인 중…", start: "PIN 입력 후 시작", enter: "PIN 6자리 입력", wrong: "PIN이 틀렸습니다. 남은 횟수: ", erase: "삭제", back: "뒤로", end: "종료하고 잠그기",
    forward: "눌러서 전진", reverse: "눌러서 후진", ready: "손을 떼거나 연결이 끊기면 멈춥니다", go_forward: "연습: 차가 전진합니다", go_back: "연습: 차가 후진합니다", far: "거리", delay: "지연", connecting: "연결 중…",
    zones: ["왼쪽 앞", "앞", "오른쪽 앞", "왼쪽 뒤", "뒤", "오른쪽 뒤"], too_close: "너무 가까움", picture: "차 주변 초음파 센서", none_near: "너무 가까운 물체 없음",
    reasons: {released: "멈춤", lost: "연결이 끊겨 멈춤", slow: "연결이 느려 시작하지 않음", close: "너무 가까워 멈춤", sensors: "초음파 센서를 읽을 수 없어 멈춤", unsupported: "이 차의 초음파 센서는 읽을 수 없습니다", driving: "차가 정지 상태가 아니어서 멈춤", limit: "10 m에 도달했습니다. 손을 떼고 다시 누르세요"},
    no: {close: "너무 가까움", sensors: "센서 없음", unsupported: "지원 안 함", driving: "정지 아님"},
    closed: {4012: "다른 휴대폰이 사용 중입니다", 4013: "차가 움직여 종료했습니다", 4014: "웹사이트에서 사용 중입니다", 0: "연결이 끊겨 멈춤"}, result: "지난 연습", presses: "회", lost: "끊김",
  },
  en: {
    creep: {
      on: "With it the car really goes forward and back", result: "Last time", restart: "Going back is switched on. It appears after the car was turned off and on.", more: "Add going back and shifting", live: "The car really moves", switch_on: "Really move the car", switch_off: "Back to rehearsal", next: "Saved. It works from the next start of the car.",
      confirm: "With this on, the car really goes forward or back while you hold the button.\n\nOnly on closed, level ground. You have to sit in the driver's seat with the belt on and your foot over the brake. From P take your hands off the wheel, within a cruise you steer. People and low objects are not detected.\n\nGoing back has not been tested in a car yet. Switch it on?",
      failed: "Not saved, please try again", help: "Enter the PIN first. Only on closed, level ground. Sit in the driver's seat with the belt on and your foot over the brake. From P take your hands off the wheel, within a cruise you steer.",
      engage: "Hold the brake, shift to D and engage the cruise with the car's button. Keep the brake pressed", ready: "Release the brake, keep your foot over it, then hold to go forward", going: "The car goes forward. Let go to stop", blind: "The sensors are off. Watch the way ahead yourself", speed: "Speed",
      held: "The cruise still holds the car. Press the brake and switch the cruise off",
      why: {need_engage: "Hold the brake, shift to D and press SET (-) on the steering wheel to engage the cruise. Keep the brake pressed", auto_hold: "Switch AUTO HOLD off with its button in the car first. The cruise cannot be engaged while it is active", engaged_before: "Keep the brake pressed! This is an ordinary cruise and would speed up. Cancel it, hold the brake and engage it again", no_answer: "Do not engage the cruise, it would be an ordinary one and speed up. The control does not answer. If you have just changed the setting, turn the car off and on again", released: "Let go, the car holds", lost: "Connection lost, the car holds", slow: "Connection too slow, not started", limit: "10 m reached. Let go and press again", fast: "Too fast, stopped", close: "Too close ahead, stopped", brake: "The brake is pressed. Release it and press again", gas: "The gas pedal is pressed, stopped", gear: "Shift to D", belt: "Fasten the seat belt", door: "A door is open, stopped", parking_brake: "Release the parking brake", can: "Bad data from the car, stopped", aeb: "The car's collision braking is active, stopped", inactive: "The cruise is off, stopped"},
      park: {ready: "Release the brake, take your hands off the wheel and hold forward or back. The car shifts by itself and moves after about 3 seconds", begin: "The car is shifting, keep holding", forward: "The car goes forward. Let go to stop", back: "The car goes back. Let go to stop", shift: "Hold the brake and shift to P yourself! The car did not do it", end: "The car stops and shifts to P. Do not leave it yet", blind: "The sensors are off. Watch all around yourself", missing: "No answer from", why: {untested: "Moving from P is not open yet, the parking computer keeps sending in between. For going forward you can use D and SET", not_park: "Shift to P first", moving: "The car has to stand first", brake: "Release the brake, keep your foot over it and press again", lamp: "Switch the turn signals and hazard lamps off first", busy: "The car's brake or parking function is in use, try again in a moment", parking: "The car's own parking is active", openpilot: "Switch the cruise off first", gas: "The gas pedal is pressed, stopped", belt: "Fasten the seat belt", door: "A door is open, stopped", can: "Bad data from the car, stopped", silent: "Nothing heard from the parking computer", fault: "The steering reports a fault, turn the car off and on", hands: "Take your hands off the wheel", fast: "Too fast, stopped", released: "Let go, the car stands", lost: "Connection lost, the car stands", limit: "10 m reached. Let go and press again", slow: "Connection too slow, not started", close: "Too close, stopped", sensors: "No parking sensors, it does not go back", no_answer: "The car did not answer and did not move. For going forward you can still use D and SET", let_go: "The car took the control back, stopped", no_gear: "The gear did not go in, stopped", no_move: "The car did not move, stopped. Look whether something is in the way"}},
    },
    title: "Move by phone", rehearsal: "Rehearsal, the car does not move", help: "Only in your own network, never in a public Wi-Fi. Have somebody in the seat with the brake held.",
    network: "Phone and device in the same network", network_no: "Connect to the hotspot of the device or the same Wi-Fi, and open this page by the IP address of the device", password_no: "The hotspot of the device still has the public default password. Change it in the network settings of the device first",
    password_unknown_no: "The password setting of the hotspot cannot be read, so it may not be safe", awake: "Car is awake and stands still", awake_no: "Wake the car with its key first, keep it standing and the cruise off",
    sensors: "Parking sensors work", sensors_no: "No parking sensors. They switch on in R, with the brake held", unsupported_no: "The parking sensors of this car cannot be read",
    pin: "PIN is set", none_no: "With the car off, set a PIN on the device: FormosaLink, Move", blocked_no: "Locked after too many wrong PINs. Set a new PIN on the device",
    offline: "The device does not answer", checking: "Checking…", start: "Enter PIN to start", enter: "Enter the 6-digit PIN", wrong: "Wrong PIN. Tries left: ", erase: "Delete", back: "Back", end: "End and lock",
    forward: "Hold to go forward", reverse: "Hold to go back", ready: "Stops when you let go or the connection ends", go_forward: "Rehearsal: the car would go forward", go_back: "Rehearsal: the car would go back", far: "Distance", delay: "Delay", connecting: "Connecting…",
    zones: ["front left", "front", "front right", "rear left", "rear", "rear right"], too_close: "Too close", picture: "Parking sensors around the car", none_near: "Nothing is too close",
    reasons: {released: "Stopped", lost: "Connection lost, stopped", slow: "Connection too slow, not started", close: "Too close, stopped", sensors: "No parking sensors, stopped", unsupported: "The parking sensors of this car cannot be read", driving: "The car does not stand still, stopped", limit: "10 m reached. Let go and press again"},
    no: {close: "Too close", sensors: "No sensors", unsupported: "Not supported", driving: "Not standing"},
    closed: {4012: "Another phone took over", 4013: "The car drives, ended", 4014: "A phone on the website is using it", 0: "Connection lost, stopped"}, result: "Last rehearsal", presses: "presses", lost: "lost",
  },
};

/** The six zones of the parking sensors around the car. Gray means nothing is known, which is not the same as free. */
function remoteMovePicture(zones, label) {
  const NS = "http://www.w3.org/2000/svg";
  const draw = (tag, values, parent) => {
    const node = document.createElementNS(NS, tag);
    for (const [name, value] of Object.entries(values)) node.setAttribute(name, value);
    parent?.appendChild(node);
    return node;
  };
  const svg = draw("svg", {viewBox: "0 0 200 200", role: "img", "aria-label": label});
  const arcs = ["M52 46Q58 29 76 24", "M86 21Q100 18 114 21", "M124 24Q142 29 148 46"];
  for (let zone = 0; zone < 6; zone++) {
    draw("path", {d: arcs[zone % 3], class: "remote-move-zone", "data-level": zones ? zones[zone] : "unknown", ...(zone > 2 && {transform: "matrix(1 0 0 -1 0 200)"})}, svg);
  }
  draw("rect", {x: 70, y: 40, width: 60, height: 120, rx: 18, class: "remote-move-car"}, svg);
  draw("rect", {x: 78, y: 66, width: 44, height: 20, rx: 6, class: "remote-move-glass"}, svg);
  draw("rect", {x: 80, y: 134, width: 40, height: 12, rx: 4, class: "remote-move-glass"}, svg);
  return svg;
}

function remoteMoveCard({connect = (url) => new WebSocket(url)} = {}) {
  const text = REMOTE_MOVE_TEXT[LANG] || REMOTE_MOVE_TEXT.en;
  const EVERY = 100, QUIET = 600, ASK = 3000;
  const make = (tag, className, content) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (content !== undefined) node.textContent = content;
    if (tag === "button") node.type = "button";
    return node;
  };
  const write = (node, value) => { if (node.textContent !== value) node.textContent = value; };
  const card = make("section", "setting remote-move");
  card.id = "remoteMove";
  const head = make("div", "remote-move-head");
  const note = make("span", "remote-move-note", text.rehearsal);
  head.append(make("strong", "", text.title), note);
  const say = make("p", "remote-move-say");
  say.setAttribute("role", "status");
  const body = make("div", "remote-move-body");
  card.append(head, say, body);

  let view = "", parts = {}, socket = null, status = null, heard = 0, pin = "";
  let holding = null, press = 0, seq = 0, asked = -ASK, asking = false, closed = null, result = null, creeps = false, held = false, drove = false, alarmed = false, notice = "";
  const now = () => performance.now();
  const visible = () => card.isConnected && card.getClientRects().length > 0 && !document.hidden;
  const live = () => socket !== null && status !== null && now() - heard < QUIET;
  const send = (value) => { if (socket?.readyState === 1 && socket.bufferedAmount < 2000) socket.send(JSON.stringify(value)); };
  const tone = (kind, value) => { say.dataset.tone = kind; write(say, value); };

  // Before: what is missing

  function showChecks() {
    view = "checks"; parts = {};
    const list = make("ul", "remote-move-checks"), start = make("button", "remote-move-start", text.start);
    parts.rows = ["network", "awake", "sensors", "pin"].map((name) => { const row = make("li", "", text.checking); row.dataset.state = "wait"; row.dataset.name = name; list.appendChild(row); return row; });
    start.disabled = true;
    start.onclick = open;
    parts.start = start;
    parts.help = make("p", "muted", creeps ? text.creep.help : text.help);
    parts.turn = make("button", "remote-move-turn");
    parts.turn.hidden = true;
    parts.more = make("button", "remote-move-turn", text.creep.more);
    parts.more.hidden = true;
    parts.more.onclick = () => void turn(true);
    body.replaceChildren(list, parts.help, start, parts.more, parts.turn);
    asked = -ASK;
  }
  /** Whether a held button really moves the car. Said in the head of the card all the time. */
  function mode(creep) {
    creeps = creep === true;
    write(note, creeps ? text.creep.live : text.rehearsal);
    note.dataset.live = String(creeps);
  }
  async function turn(on) {
    if (on && !confirm(text.creep.confirm)) return;
    parts.turn.disabled = parts.more.disabled = true;
    let saved = false;
    try {
      const response = await fetch("/api/move/creep", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({on})});
      saved = response.ok && (await response.json()).ok === true;
    } catch { /* Told below. */ }
    parts.turn.disabled = parts.more.disabled = false;
    closed = null; result = null;
    notice = saved ? text.creep.next : text.creep.failed;
    asked = -ASK;
  }
  const row = (index, good, value) => { parts.rows[index].dataset.state = good === null ? "wait" : good ? "yes" : "no"; write(parts.rows[index], value); };
  function summary() {
    const parts = [`${result.presses} ${text.presses}`];
    if (result.delay !== null) parts.push(`${text.delay} ${result.delay} ms（≤ ${result.worst} ms）`);
    if (result.lost) parts.push(`${text.lost} ${result.lost}`);
    return `${creeps ? text.creep.result : text.result}: ${parts.join("・")}`;
  }
  async function ask() {
    asking = true;
    let value = null;
    try { value = await (await fetch("/api/move", {cache: "no-store"})).json(); } catch { /* The next look may work. */ }
    asking = false;
    asked = now();
    if (view !== "checks") return;
    const reached = value?.ok === true, near = reached && value.refused === null;
    row(0, near, near ? text.network : text[`${value?.refused}_no`] || text.offline);
    row(1, near ? value.still : null, near ? value.still ? text.awake : text.awake_no : text.awake);
    row(2, near && value.still ? value.sensors === "on" : null, near && value.still && value.sensors !== "on" ? (value.creep === true ? text.creep.blind : text[value.sensors === "unsupported" ? "unsupported_no" : "sensors_no"]) : text.sensors);
    row(3, near ? value.pin === "locked" : null, near ? text[`${value.pin}_no`] || text.pin : text.pin);
    mode(near && value.creep === true);
    write(parts.help, creeps ? text.creep.help : text.help);
    parts.turn.hidden = !near || typeof value.creep !== "boolean";
    parts.more.hidden = !(near && creeps && value.back === false);  // switched on before there was a way back
    write(parts.turn, creeps ? text.creep.switch_off : text.creep.switch_on);
    parts.turn.dataset.danger = String(!creeps);
    parts.turn.onclick = () => void turn(!creeps);
    parts.start.disabled = !(near && value.still && value.pin === "locked");
    if (held) tone("stop", text.creep.held);
    else if (notice) tone("plain", notice);
    else tone(closed === null ? "plain" : "stop", closed !== null ? text.closed[closed] || text.closed[0] : result?.presses ? summary() : "");
  }

  // The connection

  function open() {
    if (socket) return;
    notice = ""; held = false;
    status = null; closed = null; result = null; heard = now();
    const mine = socket = connect(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/move/ws`);
    mine.onmessage = (event) => {
      if (socket !== mine) return;
      let value;
      try { value = JSON.parse(event.data); } catch { return; }
      if (value?.type !== "status") return;
      const before = status;
      status = value; heard = now();
      if (before?.state === "moving" && value.state === "stopped" && value.reason !== "released") navigator.vibrate?.(200);
      if (value.creep && value.token) {  // answered at once: the car stops when the last answer gets old
        if (holding) tell();
        else send({type: "here", tick: value.tick});
      }
      draw();
    };
    mine.onclose = (event) => { if (socket === mine) leave(event.code === 1000 && view === "pin" ? null : event.code || 0); };
    showPin();
  }
  function leave(code) {
    const old = socket;
    held = status?.creep?.session === true && !status.creep.park;
    release();
    if (old?.readyState === 1) old.send(JSON.stringify({type: "lock"}));
    socket = null; status = null; pin = ""; closed = code;
    old?.close();
    showChecks();
    if (held) tone("stop", text.creep.held);
    else if (closed === null) tone("plain", "");
    else tone("stop", text.closed[closed] || text.closed[0]);
  }

  // The PIN

  function showPin() {
    view = "pin"; pin = ""; parts = {};
    const dots = make("div", "remote-move-dots"), keys = make("div", "remote-move-keys");
    dots.setAttribute("role", "img");
    for (let i = 0; i < 6; i++) dots.appendChild(make("i"));
    for (const digit of "123456789") keys.appendChild(key(digit, () => type(digit)));
    keys.append(key(text.back, () => leave(null)), key("0", () => type("0")), key(text.erase, () => { pin = pin.slice(0, -1); draw(); }));
    parts.dots = dots;
    body.replaceChildren(dots, keys);
    draw();
  }
  function key(label, action) { const node = make("button", "remote-move-key", label); node.onclick = action; return node; }
  function type(digit) {
    if (!live()) return;
    pin += digit;
    if (pin.length === 6) { const value = pin; pin = ""; press = seq = 0; send({type: "pin", pin: value}); }
    draw();
  }

  // Holding

  function showDrive() {
    view = "drive"; parts = {ways: {}};
    const frame = make("div", "remote-move-frame"), line = make("p", "remote-move-line"), near = make("p", "remote-move-near"), end = make("button", "remote-move-end", text.end);
    for (const way of ["forward", "back"]) {
      const button = make("button", "remote-move-hold"), why = make("small");
      button.dataset.way = way;
      button.append(make("b", "", text[way === "forward" ? "forward" : "reverse"]), why);
      button.addEventListener("pointerdown", (event) => {
        if (event.button) return;
        event.preventDefault();
        try { button.setPointerCapture(event.pointerId); } catch { /* It is gone already. */ }
        hold(way);
      });
      for (const kind of ["pointerup", "pointercancel", "lostpointercapture", "blur", "keyup"]) button.addEventListener(kind, () => { if (holding === way) release(); });
      button.addEventListener("pointermove", (event) => {
        const box = button.getBoundingClientRect();
        if (holding === way && (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom)) release();
      });
      button.addEventListener("keydown", (event) => { if (event.key === " " || event.key === "Enter") { event.preventDefault(); if (!event.repeat) hold(way); } });
      button.addEventListener("contextmenu", (event) => event.preventDefault());
      parts.ways[way] = {button, why};
    }
    end.onclick = () => { release(); send({type: "lock"}); };
    parts.soon = make("p", "remote-move-near");
    Object.assign(parts, {frame, line, near, end});
    body.replaceChildren(parts.soon, parts.ways.forward.button, frame, near, parts.ways.back.button, line, end);
  }
  function hold(way) {
    if (holding || !live() || status.blocked[way] || !["ready", "stopped"].includes(status.state)) return;
    holding = way; press++;
    tell();
  }
  function tell() { send({type: "hold", press, seq: seq++, tick: status.tick, way: holding}); }
  function release() {
    if (!holding) return;
    holding = null;
    send({type: "release", press});
  }

  function draw() {
    if (socket === null) return;
    if (status?.token) { mode(!!status.creep); if (view !== "drive") showDrive(); }
    else if (view === "drive") { const last = status?.result; status.creep = {session: drove}; leave(null); result = last ?? null; if (result?.presses) tone("plain", summary()); return; }
    if (view === "pin") {
      [...parts.dots.children].forEach((dot, i) => { dot.dataset.on = String(i < pin.length); });
      parts.dots.setAttribute("aria-label", `${pin.length} / 6`);
      const tries = status?.tries;
      if (!status) tone("plain", text.connecting);
      else if (status.state === "blocked") tone("stop", text.blocked_no);
      else if (status.state === "none") tone("stop", text.none_no);
      else tone(tries < 5 ? "stop" : "plain", tries < 5 ? text.wrong + tries : text.enter);
      return;
    }
    const moving = status.state === "moving", creep = status.creep;
    drove = creep?.session === true && !creep.park;  // only a cruise is left behind
    parts.ways.back.button.hidden = !!creep && !creep.park;
    if (creep?.park) {
      const shaken = alarmed;
      alarmed = creep.shift === true;
      const words = text.creep.park, why = creep.reason, bad = why && why !== "released" && why !== "brake" && why !== "not_park" && why !== "untested";
      if (creep.shift) { tone("stop", words.shift); if (!shaken) navigator.vibrate?.([400, 150, 400, 150, 400]); }
      else if (creep.phase === "end") tone("stop", `${words.why[why] ? words.why[why] + "。" : ""}${words.end}`);
      else if (moving) tone("go", creep.phase === "go" && creep.speed > .05 ? words[status.way] : words.begin);
      else if (why) tone(bad ? "stop" : "plain", (words.why[why] || words.why.slow) + (why === "no_answer" && creep.missing?.length ? `（${words.missing}: ${creep.missing.join(", ")}）` : ""));
      else tone("plain", words.ready);
    } else if (creep) {
      const why = creep.reason;
      if (moving) tone("go", text.creep.going);
      else if (!creep.session) tone(why && why !== "need_engage" ? "stop" : "plain", text.creep.why[why] || text.creep.engage);
      else if (why && why !== "brake" || why && status.state === "stopped") tone(why === "released" ? "plain" : "stop", text.creep.why[why] || why);
      else tone("plain", text.creep.ready);
    } else if (moving) tone("go", text[`go_${status.way}`]);
    else if (status.state === "stopped") tone(status.reason === "released" ? "plain" : "stop", text.reasons[status.reason]);
    else tone("plain", text.ready);
    for (const [way, {button, why}] of Object.entries(parts.ways)) {
      const no = status.blocked[way];
      button.setAttribute("aria-disabled", String(!!no));
      button.dataset.held = String(moving && status.way === way);
      write(why, no && !(creep && no === "driving") ? text.no[no] : "");
    }
    write(parts.line, [...(creep ? [`${text.creep.speed} ${(creep.speed * 3.6).toFixed(1)} km/h`] : []), `${text.far} ${status.moved.toFixed(1)} m`, ...(status.delay === null ? [] : [`${text.delay} ${status.delay} ms`])].join("・"));
    const close = status.zones?.map((level, i) => level === 3 ? text.zones[i] : "").filter(Boolean) ?? [];
    write(parts.near, !status.zones && creep ? (creep.park ? text.creep.park.blind : text.creep.blind) : !status.zones ? text.no[status.blocked.forward === "unsupported" ? "unsupported" : "sensors"] : close.length ? `${text.too_close}: ${close.join("・")}` : text.none_near);
    write(parts.soon, creep?.restart && !creep.park ? text.creep.restart : "");
    parts.near.dataset.close = String(close.length > 0 || !status.zones && !!creep);
    const shown = JSON.stringify(status.zones);
    if (parts.shown !== shown) { parts.shown = shown; parts.frame.replaceChildren(remoteMovePicture(status.zones, text.picture)); }
  }

  const away = () => release();
  const hidden = () => { if (document.hidden) release(); };
  window.addEventListener("blur", away);
  window.addEventListener("pagehide", away);
  document.addEventListener("visibilitychange", hidden);
  let gone = 0;
  const clock = setInterval(() => {
    if (!visible()) {  // another page or group, or the phone is put away
      release();
      if (++gone > 20 || !card.isConnected && gone > 1) {
        if (socket) leave(null);
        if (!card.isConnected) {
          clearInterval(clock);
          window.removeEventListener("blur", away);
          window.removeEventListener("pagehide", away);
          document.removeEventListener("visibilitychange", hidden);
        }
      }
      return;
    }
    gone = 0;
    if (view === "checks") { if (!asking && now() - asked >= ASK) void ask(); return; }
    if (socket && now() - heard > (status ? 3000 : 8000)) { leave(0); return; }
    if (holding && !live()) release();
    else if (holding && !status.creep) tell();
    if (view === "drive" && !live()) tone("stop", creeps ? text.creep.why.lost : text.closed[0]);
  }, EVERY);
  showChecks();
  return card;
}
