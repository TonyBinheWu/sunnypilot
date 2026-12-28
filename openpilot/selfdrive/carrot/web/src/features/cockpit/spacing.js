// Where to draw a vehicle so that the gap to our own car on the screen is the measured one. Presentation only.
// Ahead the sensors report its near end, behind us its middle, both from our front bumper. Same rule as ui/onroad/scene_spacing.py.
const EGO=4.7,LENGTH={car:4.6,van:5.1,vehicle:4.6,unknown:4.6,truck:8.2,bus:10.5,motorcycle:2.1,bicycle:1.8,person:.5};

/** Middle of the drawn vehicle from the middle of our own. ego, other: how much larger than life the two are drawn. */
export function displayX(x,kind='car',{ego=1,other=1}={}){
  const length=LENGTH[kind]??.5,reach=(EGO*ego+length*other)/2,touching=-(EGO+length/2);
  if(x>=0)return reach+x;
  if(x<=touching)return x-touching-reach;
  return reach*(1-2*x/touching); // beside us: pass smoothly from one end to the other
}
/** One in a parking space: its middle is known, it stands on the drawn space. */
export const parkedX=(x,ego=1)=>x+EGO/2*ego;
export const displayed=(object,options)=>({...object,x:object.parked?parkedX(object.x,options?.ego):displayX(object.x,object.kind,options)});
