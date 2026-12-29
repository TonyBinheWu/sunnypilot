import * as T from 'three';

// Fade the road pass behind the same live ego mesh. No image captures,
// extra WebGL contexts, model copies or full-resolution render targets.
export function createParkedStudio(scene,world,egoPivot,shadow){
  const studio=new T.Scene(),pivot=new T.Group();
  pivot.scale.y=-1;
  studio.add(pivot);
  for(const light of scene.children)if(light.isLight)studio.add(light.clone());
  const contact=new T.InstancedMesh(shadow.geometry,shadow.material,1);
  contact.frustumCulled=false;
  studio.add(contact);
  const floor=new T.Mesh(new T.PlaneGeometry(2,2),new T.ShaderMaterial({
    depthTest:false,depthWrite:false,blending:T.CustomBlending,
    blendSrc:T.SrcAlphaFactor,blendDst:T.OneMinusSrcAlphaFactor,
    blendSrcAlpha:T.OneFactor,blendDstAlpha:T.OneMinusSrcAlphaFactor,
    uniforms:{alpha:{value:0},night:{value:true},plain:{value:false},top:{value:new T.Vector3()},low:{value:new T.Vector3()}},
    vertexShader:`varying vec2 v;
    void main(){v=uv;gl_Position=vec4(position.xy,0.,1.);}`,
    fragmentShader:`varying vec2 v;
    uniform float alpha;
    uniform bool night,plain;
    uniform vec3 top,low;
    void main(){
      if(plain){gl_FragColor=vec4(mix(low,top,v.y),alpha);return;}
      vec2 p=v-vec2(.50,.43);
      float pool=exp(-dot(p*vec2(5.,12.),p*vec2(5.,12.)));
      float halo=exp(-dot(p,p)*5.);
      vec3 base=night?vec3(.045,.082,.118):vec3(.72,.79,.85);
      vec3 glow=night?vec3(.15,.245,.31):vec3(.97,.99,1.);
      gl_FragColor=vec4(mix(base,glow,halo)+pool*vec3(.045,.08,.09),alpha);
    }`,
  }));
  floor.renderOrder=-1000;
  floor.frustumCulled=false;
  studio.add(floor);
  function restore(){
    if(egoPivot.parent===pivot)world.add(egoPivot);
  }
  // tones: colours of the sky, top and bottom, for a scene without the light of the studio
  function render(renderer,camera,fade,night,tones=null){
    if(egoPivot.parent!==pivot)pivot.add(egoPivot);
    floor.material.uniforms.alpha.value=fade;
    floor.material.uniforms.night.value=night;
    floor.material.uniforms.plain.value=!!tones;
    if(tones){floor.material.uniforms.top.value.set(...tones[0]);floor.material.uniforms.low.value.set(...tones[1]);}
    contact.instanceMatrix.array.set(shadow.instanceMatrix.array.subarray(0,16));
    contact.instanceMatrix.needsUpdate=true;
    renderer.autoClear=true;
    if(fade<1){
      // Leave other vehicles' shadows in the road pass.
      shadow.instanceMatrix.array.fill(0,0,16);
      shadow.instanceMatrix.needsUpdate=true;
      renderer.render(scene,camera);
      renderer.autoClear=false;
      renderer.clearDepth();
    }
    renderer.render(studio,camera);
    renderer.autoClear=true;
  }
  function dispose(){
    restore();
    contact.dispose();
    floor.material.dispose();
    floor.geometry.dispose();
  }
  return {render,restore,dispose};
}
