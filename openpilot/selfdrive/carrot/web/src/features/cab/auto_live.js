/** Opens the live picture once per drive. Whoever leaves it stays where they went until the next drive. */
export function createAutoLive(){
  let done=false,off=0;
  return (at,{on,started,home})=>{
    if(started===false){off||=at;if(at-off>5000)done=false;return false;} // a short gap is not a new drive
    if(started!==true)return false;
    off=0;
    if(done)return false;
    done=true;
    return on&&home;
  };
}
