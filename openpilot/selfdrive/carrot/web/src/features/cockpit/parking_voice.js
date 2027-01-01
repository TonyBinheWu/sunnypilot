// The steps into a parking space spoken aloud, because the driver looks around and not at the screen. Only on the screen where the button was pressed.
// After andy741217's tesla.html (carrotpilot KSDV1, 0a2563c0). Sound only, the car is not controlled.
const WORDS={
  'zh-tw':{stop:'停，踩煞車',lost:'收不到車輛資料，踩煞車',left:(n,m)=>m?`剩 ${n} 公尺`:`剩 ${n*3} 英尺`,behind:'看後面',wheel:'方向盤',comma:'，'},
  zh:{stop:'停，踩刹车',lost:'收不到车辆数据，踩刹车',left:(n,m)=>m?`剩 ${n} 米`:`剩 ${n*3} 英尺`,behind:'看后面',wheel:'方向盘',comma:'，'},
  en:{stop:'Stop, brake',lost:'No data from the car, brake',left:(n,m)=>m?`${n} metre${n>1?'s':''} left`:`${n*3} feet left`,behind:'look behind you',wheel:'steering wheel ',comma:', '},
  ko:{stop:'정지, 브레이크를 밟으세요',lost:'차량 정보가 없습니다. 브레이크를 밟으세요',left:(n,m)=>m?`${n}미터 남았습니다`:`${n*3}피트 남았습니다`,behind:'뒤를 확인하세요',wheel:'핸들을 ',comma:', '}};
const MOVING=['forward','swing','back','straight'],REPEAT=2000,CORRECT=4000;

/** speak(text): says it at once. speaking(): something is still being said. */
export function createParkingVoice({speak,speaking=()=>false,tr=text=>text}){
  let mine=false,began=0,key='',seen='',since=0,far=9,at=-Infinity,wrong=null,seenAt=0,lost=0,rolled=false;
  const say=(text,now)=>{at=now;speak(text);};
  const forget=()=>{key=seen='';far=9;wrong=null;lost=0;rolled=false;};
  return {
    /** The button was pressed here, now this screen speaks. */
    begin(now){mine=true;began=now;seenAt=now;forget();},
    end(){mine=false;forget();},
    get on(){return mine;},
    /** g: the guide or null, step: what is shown, quiet: a warning of the device is on and nothing may talk over it. */
    update(now,g,step,{speed=0,lang='zh-tw',metric=true,quiet=false,data=true,ended=''}={}){
      if(!mine)return;
      const w=WORDS[lang]||WORDS.en;
      if(!data){ // nothing is known any more while the car may still roll
        if(rolled&&!quiet&&now-seenAt>1200&&now-at>REPEAT&&lost<3){lost++;say(w.lost,now);}
        return;
      }
      seenAt=now;lost=0;
      if(!g){if(ended&&key&&!quiet){say(ended,now);this.end();}else if(now-began>3000)this.end();return;}
      rolled=MOVING.includes(g.phase)&&speed>.05;
      if(quiet)return;
      if(step.alarm){ // again and again until the car stands
        if(key!=='alarm'||speed>.05&&now-at>REPEAT){key='alarm';say(w.stop+(step.near?w.comma+step.near:''),now);}
        seen='';return;
      }
      if(step.title!==seen){seen=step.title;since=now;}
      const stops=step.stop===true,id=g.phase+'|'+step.title;
      if(id!==key){
        if(!stops&&now-since<300)return; // a word that only flickers is not said
        key=id;far=step.left>0?Math.ceil(step.left):9;wrong=null;
        const more=['back','straight'].includes(g.phase)?w.behind:step.sub&&step.say!==false?tr(step.sub):'';
        say(tr(step.title)+(more?w.comma+more:''),now);return;
      }
      if(stops&&speed>.05&&now-at>REPEAT){say(w.stop,now);return;}
      if(!MOVING.includes(g.phase)||stops||speaking())return;
      wrong=step.ok?null:wrong??now;
      if(wrong!==null&&now-wrong>1000&&now-at>CORRECT){say(w.wheel+tr(step.wheel),now);return;}
      if(step.left>0&&step.left<=3&&Math.ceil(step.left)<far){far=Math.ceil(step.left);say(w.left(far,metric),now);}
    },
  };
}
