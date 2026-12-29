// What the screen keeps through the short gaps of a weak wireless link.
const STEADY=3000,KNOWN=600000,HELD=10000,TURN_HELD=4000; // ms

/** Day or night. A gap keeps what the device said last, and another answer has to last before the colours change. */
export function createDayNight(){
  let light=null,shown=null,chosen=null,told=false,since=null,below=-Infinity;
  return (at,{choice,light:said,hour})=>{
    // The light outside, not the colours the driver chose for the device
    if(said?.tunnel===true)below=at;
    if(said)light={night:(said.ambient??said.night)===true,at};
    const known=light!==null&&at-light.at<KNOWN;
    const want=choice==='dark'||choice==='device'&&(known?light.night:hour<6||hour>=18);
    // At once: the driver's choice, the first answer of the device, and the dark of a tunnel and the daylight behind it
    const now=shown===null||choice!==chosen||known&&!told||at-below<1500;
    chosen=choice;told=known;
    if(want===shown)since=null;
    else if(now){shown=want;since=null;}
    else{since??=at;if(at-since>=STEADY){shown=want;since=null;}}
    return {night:shown,known};
  };
}

/** The route to show after an answer, null when none came. A gap does not end the guidance, a new route replaces it at once. */
export function keepRoute(before,answer,at,wanted){
  // Right after another calculation, or when the device is busy, the next turn is missing for a moment. The way on is still known.
  if(answer?.coordinates.length){
    const told=answer.instruction?at:before.toldAt??-Infinity;
    return {...answer,instruction:answer.instruction||(at-told<TURN_HELD?before.instruction:null)||null,at,toldAt:told};
  }
  if(wanted&&before.coordinates.length&&at-before.at<HELD)return before;
  return {coordinates:[],instruction:null};
}
