const copy = {
  "zh-tw": ["套用建議設定","只變更下列項目，保留車型、接線與校正。","目前已符合建議設定。","已回讀確認。部分設定下次啟動生效。","請停車熄火，更新畫面後重試。","設定已變動，請重新預覽。","部分項目無法還原，請檢查設定。","原廠巡航或能力未確認，只套用畫面設定。"],
  zh: ["应用推荐设置","仅更改以下项目，保留车型、接线和校准。","已符合推荐设置。","已回读确认，部分设置下次启动生效。","请停车熄火后刷新重试。","请重新预览。","部分设置未能恢复，请检查。","仅应用显示设置。"],
  ko: ["추천 설정 적용","아래 항목만 변경합니다. 차종, 배선, 보정을 유지합니다.","이미 적용되었습니다.","저장 확인 완료. 일부 항목은 다음 시작 시 적용됩니다.","주차 후 시동을 끄고 다시 시도하세요.","설정이 변경되었습니다. 다시 확인하세요.","일부 항목을 복구할 수 없습니다.","화면 설정만 적용합니다."],
  en: ["Recommended settings","Only these values change. Vehicle, wiring and calibration stay intact.","Already up to date.","Verified. Some changes apply on next start.","Park, switch off ignition and refresh before retrying.","Settings changed. Review again.","Some values could not be restored. Check settings.","Display settings only. Stock cruise or unconfirmed capability."],
};
const labels = {
  ShowLaneInfo:"車道和路緣", ShowRadarInfo:"雷達與靜止物件", ShowDateTime:"日期時間", ShowDeviceState:"裝置狀態",
  ShowTpms:"胎壓顯示", ShowCustomBrightness:"螢幕亮度 %", ClusterHudRadarSourceColor:"雷達來源配色",
  DrivingSceneView:"駕駛畫面（0 動態 3D）", DeviceSceneDim:"場景調暗", CruiseSpeedUnitBasic:"巡航基本調整單位",
  SunnyCruisePlanner:"巡航規劃（2 純視覺前車）", DynamicExperimentalControl:"DEC（實驗模式下生效）",
};
Object.assign(labels,{Ev6AngleServo:"EV6 角度伺服（1 到 85 km/h）",SteerSpeedBands:"分段扭力",KiaTurnInAssist:"Kia 低速入彎跟隨",LaneLineCheck:"變道車道判斷（3 台灣標線）"});
const language=()=>String(globalThis.CarrotWebSettingsState?.web_language||document.documentElement.lang||"en").toLowerCase().replace("zh-hant","zh-tw");
const words=()=>copy[language()]||copy.en;
export const recommendedTitle=()=>words()[0];
export function localizeRecommended(){
  const button=document.getElementById("btnRecommendedSettings");
  if(button)button.textContent=words()[0];
}
globalThis.addEventListener("carrot:languagechange",localizeRecommended);

async function request(body){
  const response=await fetch("/api/intro/recommended",body ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)} : {cache:"no-store"});
  const state=await response.json();
  if(!response.ok||!state.ok)throw new Error(state.error);
  return state;
}

export const STEERING=["Ev6AngleServo","SteerSpeedBands","KiaTurnInAssist","LaneLineCheck"];
/** keys: only these settings, all without. */
export async function openRecommended(keys){
  const only=Array.isArray(keys)?keys:null;  // a click passes its event
  const w=words(), title=w[0], alert=text=>globalThis.appAlert(text,{title});
  try{
    const {revision,values,targets}=await request();
    const rows=Object.entries(targets).filter(([key,value])=>values[key]!==value&&(!only||only.includes(key)));
    if(!rows.length)return alert(w[2]);
    const show=x=>typeof x==="boolean"?Number(x):x??"—";
    const text=rows.map(([key,value])=>(language()==="zh-tw"?labels[key]||key:key)+"  "+show(values[key])+" → "+show(value));
    if(!only&&!("SunnyCruisePlanner" in targets))text.unshift(w[7]);
    if(!await globalThis.appConfirm([w[1],"",...text].join("\n"),{title}))return;
    await request({revision,changes:Object.fromEntries(rows)});
    await alert(w[3]);
  }catch(e){
    await alert(w[e.message==="rollback_incomplete"?6:e.message==="settings_changed"?5:4]);
  }
}
