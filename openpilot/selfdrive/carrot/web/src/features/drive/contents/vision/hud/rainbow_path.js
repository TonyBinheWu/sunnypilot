// The planned path in flowing rainbow colors, as in ui/onroad/scene_rainbow.py on the device. Display only.
export const CYCLE=34, FLOW=11; // m from red to red, m/s that the colors run ahead
export const WIDTH=.83, GLOW=1.35; // half the path in m, and how much wider its soft edge is
export const rainbowPhase=now=>Number.isFinite(now)?now/1000*FLOW%CYCLE:0;
/** 0 to 1 at a distance ahead. */
export const rainbowHue=(x,now)=>(((rainbowPhase(now)-x)/CYCLE)%1+1)%1;
export const rainbowColor=(x,now)=>`hsl(${Math.round(rainbowHue(x,now)*360)} 95% 58%)`;

export function rainbowMaterial(T){
  return new T.ShaderMaterial({transparent:true,depthWrite:false,side:T.DoubleSide,uniforms:{phase:{value:0}},
    vertexShader:'attribute float side;varying float ahead,across;void main(){ahead=position.x;across=side;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
    fragmentShader:`uniform float phase;varying float ahead,across;
void main(){
  float hue=fract((phase-ahead)/${CYCLE.toFixed(1)}),c=.798;
  vec3 rgb=.58+c*(clamp(abs(mod(hue*6.+vec3(0.,4.,2.),6.)-3.)-1.,0.,1.)-.5);
  float middle=1.-smoothstep(${(1/GLOW-.03).toFixed(3)},${(1/GLOW+.01).toFixed(3)},abs(across)),soft=.32*(1.-smoothstep(${(1/GLOW).toFixed(3)},1.,abs(across)));
  gl_FragColor=vec4(rgb,max(middle,soft)*(1.-smoothstep(62.,98.,ahead)));
}`});
}
/** Left and right end of each corner, in the order of roadRibbon. */
export const rainbowSides=count=>Float32Array.from({length:count},(_,i)=>[-1,1,1,-1,1,-1][i%6]);
