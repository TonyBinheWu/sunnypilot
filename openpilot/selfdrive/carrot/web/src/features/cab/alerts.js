// Warnings of the device repeated on this screen. The device itself stays the one that warns.
const LEVELS={critical:3,userPrompt:2,normal:1};
/** {level, title, detail} or null. level 3 covers the screen. */
export function deviceAlert(selfdriveState){
  const s=selfdriveState;
  if(!s||!s.alertSize||s.alertSize==='none')return null;
  const title=typeof s.alertText1==='string'?s.alertText1.trim():'',detail=typeof s.alertText2==='string'?s.alertText2.trim():'';
  if(!title&&!detail)return null;
  return {level:LEVELS[s.alertStatus]||1,title:title||detail,detail:title?detail:''};
}
/** Music gets quiet at once with a warning and returns slowly. */
export function duckedVolume(current,alert,dt){
  const target=!alert?1:alert.level>=2?.12:.35;
  return target<current?target:Math.min(target,current+Math.max(0,dt)/2.5);
}
