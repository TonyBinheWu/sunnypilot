/** The 3D view comes by itself for the car's animations, and the driver's page comes back afterwards.
 *
 * Into P: the view swings around the car. Into a tunnel: the map has nothing to show there. Whoever opens another page
 * meanwhile keeps it. Only a change that was seen counts, a page opened in P stays as it is. */
export function createSceneVisit(){
  let from=null,why='',was=null,below=false;
  /** car: 'park', 'drive' or null without news. swinging: the way back is still shown. Returns the page to open or null. */
  return ({panel,car,tunnel,swinging=false})=>{
    if(panel!=='scene')from=null;
    const parks=car==='park'&&was==='drive',enters=tunnel&&!below;
    if(car)was=car;
    below=tunnel;
    if(parks&&(panel==='map'||panel==='camera')){from=panel;why='park';return 'scene';}
    if(enters&&panel==='map'&&was!=='park'){from=panel;why='tunnel';return 'scene';} // the live picture shows the real one
    if(from===null)return null;
    if(why==='tunnel'&&parks)why='park';
    if(why==='park'?car==='drive'&&!swinging&&!tunnel:!tunnel){const back=from;from=null;return back;}
    return null;
  };
}
