// See parked-car-NOTICE.md for the original EV6 geometry and licence.
const [PAINT, GLASS, TRIM, RUBBER, ALLOY, DARK_ALLOY, HEAD, FRONT_TURN, REAR_TURN, MIRROR_TURN, BRAKE, REFLECTOR, PROJECTOR] =
  Array.from({length:13}, (_, index) => index);
const DEFAULT = {yaw:-.68, pitch:.25, theme:'light', lamps:{}};
// The asset interleaves quantized XYZ, normal and material in ten bytes per
// vertex. Keep that single buffer for both renderers and context restoration.
const NORMALS = Float32Array.from({length:256}, (_, n) => (n < 128 ? n : n-256)/127);

function decodeMesh(buffer) {
  const bytes = new DataView(buffer);
  if (bytes.byteLength < 12 || bytes.getUint32(0) !== 0x45563631) throw Error('Unknown parked vehicle format');
  const count = bytes.getUint32(4,true), corners = bytes.getUint32(8,true);
  if (!count || count > 65535 || !corners || corners%3 || bytes.byteLength !== 12 + count*10 + corners*2) throw Error('Incomplete parked vehicle');
  const indices = new Uint16Array(buffer,12+count*10,corners);
  for (const ix of indices) if (ix>=count) throw Error('Invalid parked vehicle index');
  return {bytes,count,indices};
}

function camera(yaw,pitch) {
  const a=Math.sin(yaw), b=Math.cos(yaw), h=Math.sin(pitch), k=Math.cos(pitch);
  return {ex:a*k,ey:b*k,ez:h,rx:-b,ry:a,ux:-a*h,uy:-b*h,uz:k};
}

// Both draw paths share the camera, curved studio reflections and per-lens
// intensities. A missed hardware frame and a stale signal both show dark lenses.
function prepareFrame(mesh, state, width, height, out) {
  const {bytes,count}=mesh, {rgb,points}=out;
  const c=camera(state.yaw,state.pitch), dark=state.theme==='dark', lamps=state.lamps || {};
  let left=Infinity, right=-Infinity, top=-Infinity, bottom=Infinity;
  for (let i=0;i<count;i++) {
    const j=i*3, base=12+i*10;
    const x=bytes.getInt16(base,true)/4096, y=bytes.getInt16(base+2,true)/4096, z=bytes.getInt16(base+4,true)/4096, dz=z-.72;
    const depth=c.ex*x+c.ey*y+c.ez*dz, factor=8/(8-depth);
    const u=(c.rx*x+c.ry*y)*factor, v=(c.ux*x+c.uy*y+c.uz*dz)*factor;
    points[j]=u; points[j+1]=v; points[j+2]=depth;
    left=Math.min(left,u);right=Math.max(right,u);bottom=Math.min(bottom,v);top=Math.max(top,v);
    const nx=NORMALS[bytes.getUint8(base+6)], ny=NORMALS[bytes.getUint8(base+7)], nz=NORMALS[bytes.getUint8(base+8)];
    const nv=Math.max(0,nx*c.ex+ny*c.ey+nz*c.ez);
    const rz=2*nz*nv-c.ez, rx=2*nx*nv-c.ex, ry=2*ny*nv-c.ey;
    const key=Math.max(0,-.46*nx+.43*ny+.76*nz);
    const sky=Math.max(0,Math.min(1,.47+.65*rz));
    const band=Math.max(0,1-Math.abs(rz-.30)*3.1);
    const sideBox=Math.max(0,1-Math.abs(rx*.87+ry*.48-.25)*2.0);
    const reflection=band*band*(.5+.5*sideBox);
    const grazing=(1-nv)*(1-nv);
    const lampOn=(x<0 ? lamps.left : lamps.right)===true;
    const kind=bytes.getUint8(base+9);
    let r,g,b;
    if (kind===PAINT) {
      const level=.41+.22*key+.21*sky+.125*Math.max(0,nz)+.13*reflection+.035*grazing;
      r=level*.995;g=level*1.007;b=level*1.018;
    } else if (kind===GLASS) {
      const upper=Math.max(0, Math.min(1, (z-.98)/.52));
      const softbox=Math.max(0, 1-Math.abs(x*.62+y*.21+z*.91-1.52)*1.8);
      const level=.033+.16*sky+.095*reflection+.065*grazing+.084*upper+.09*softbox*softbox;
      r=level*.85;g=level*1.04;b=level*1.24;
    } else if (kind===ALLOY || kind===DARK_ALLOY) {
      const level=kind===ALLOY ? .37+.22*key+.18*sky+.20*reflection : .079+.06*key+.085*sky+.10*reflection;
      r=level*.97;g=level;b=level*1.04;
    } else if (kind===HEAD || kind===FRONT_TURN || kind===PROJECTOR) {
      if (kind===FRONT_TURN && lampOn) { r=1;g=.62;b=.015; }
      else if (kind===HEAD && (lamps.lowBeam===true || lamps.highBeam===true)) {
        const level=(lamps.highBeam===true?.48:.31)+.1*key+.1*reflection;
        r=level*.89;g=level*1.07;b=level*1.23;
      }
      else if (lamps.highBeam===true) { r=.98;g=1;b=1; }
      else if (lamps.lowBeam===true) { r=.86;g=.94;b=1; }
      else {
        const level=(kind===HEAD?.13:.32)+.13*key+.11*reflection;
        r=level*.86;g=level;b=level*1.09;
      }
    } else if (kind===BRAKE || kind===REFLECTOR) {
      const active=kind===BRAKE && lamps.brake===true, tail=kind===BRAKE && lamps.tail===true;
      r=active?1:tail?.71:.33+.13*key;g=active?.09: .035;b=active?.045:.055;
    } else if (kind===REAR_TURN || kind===MIRROR_TURN) {
      r=lampOn?1:.27;g=lampOn?.59:.25;b=lampOn?.012:.22;
    } else {
      const level=kind===RUBBER ? .065+.052*key+.025*sky : .072+.064*key+.046*sky+.028*reflection;
      r=level*.96;g=level;b=level*1.04;
    }
    const emitting=(lampOn && (kind===FRONT_TURN || kind===REAR_TURN || kind===MIRROR_TURN))
      || (kind===BRAKE && (lamps.brake===true || lamps.tail===true))
      || ((kind===HEAD || kind===FRONT_TURN || kind===PROJECTOR) && (lamps.lowBeam===true || lamps.highBeam===true));
    const intensity=dark && !emitting ? .81 : 1;
    rgb[j]=Math.min(255,Math.round(r*intensity*255));
    rgb[j+1]=Math.min(255,Math.round(g*intensity*255));
    rgb[j+2]=Math.min(255,Math.round(b*intensity*255));
  }
  const scale=Math.min(width*.92/Math.max(3.03,right-left),height*.86/Math.max(.6,top-bottom));
  const ox=width/2-(right+left)*scale/2, oy=height*.5+(top+bottom)*scale/2;
  for (let j=0;j<points.length;j+=3) { points[j]=ox+points[j]*scale;points[j+1]=oy-points[j+1]*scale; }
  return (x,y) => {
    const depth=c.ex*x+c.ey*y-c.ez*.72, factor=8/(8-depth);
    return [ox+scale*factor*(c.rx*x+c.ry*y),oy-scale*factor*(c.ux*x+c.uy*y-c.uz*.72)];
  };
}

function shadows(ctx, project, dark, behind=false) {
  function ellipse(x,y,w,l,alpha) {
    const p=project(x,y), px=project(x+w,y), py=project(x,y+l);
    ctx.save();
    ctx.transform(px[0]-p[0],px[1]-p[1],py[0]-p[0],py[1]-p[1],p[0],p[1]);
    const glow=ctx.createRadialGradient(0,0,0,0,0,1);
    glow.addColorStop(0,'rgba(16,21,26,'+alpha+')');glow.addColorStop(.55,'rgba(16,21,26,'+alpha*.72+')');glow.addColorStop(1,'rgba(16,21,26,0)');
    ctx.fillStyle=glow;ctx.fillRect(-1,-1,2,2);ctx.restore();
  }
  // destination-over appends each layer behind the previous one.
  if (!behind) ellipse(0,0,1.68,3.12,dark?.9:.36);
  for (const x of [-.85,.85]) for (const y of [-1.38,1.49]) ellipse(x,y,.44,.62,.47);
  if (behind) ellipse(0,0,1.68,3.12,dark?.9:.36);
}

function gpuSurface(canvas,indices,frame) {
  const gl=canvas.getContext('webgl',{alpha:true,antialias:true,depth:true,premultipliedAlpha:true,preserveDrawingBuffer:false});
  if (!gl || gl.isContextLost()) return null;
  const program=gl.createProgram(), shaders=[];
  function attach(type,code) {
    const shader=gl.createShader(type);shaders.push(shader);gl.shaderSource(shader,code);gl.compileShader(shader);
    if (!gl.getShaderParameter(shader,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
    gl.attachShader(program,shader);
  }
  attach(gl.VERTEX_SHADER,'attribute vec3 position;attribute vec4 color;uniform vec2 size;varying lowp vec4 ink;void main(){gl_Position=vec4(2.0*position.x/size.x-1.0,1.0-2.0*position.y/size.y,-position.z*.15,1.0);ink=color;}');
  attach(gl.FRAGMENT_SHADER,'precision mediump float;varying lowp vec4 ink;void main(){gl_FragColor=ink;}');
  gl.linkProgram(program);shaders.forEach(shader=>gl.deleteShader(shader));
  if (!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
  const position=gl.getAttribLocation(program,'position'), color=gl.getAttribLocation(program,'color'), size=gl.getUniformLocation(program,'size');
  const positions=gl.createBuffer(), colors=gl.createBuffer(), elements=gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER,positions);gl.bufferData(gl.ARRAY_BUFFER,frame.points.byteLength,gl.DYNAMIC_DRAW);
  gl.bindBuffer(gl.ARRAY_BUFFER,colors);gl.bufferData(gl.ARRAY_BUFFER,frame.rgb.byteLength,gl.DYNAMIC_DRAW);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,elements);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,indices,gl.STATIC_DRAW);
  gl.clearColor(0,0,0,0);gl.enable(gl.DEPTH_TEST);
  return {
    paint(width,height,frame) {
      gl.viewport(0,0,width,height);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.useProgram(program);
      gl.uniform2f(size,width,height);
      gl.bindBuffer(gl.ARRAY_BUFFER,positions);gl.bufferSubData(gl.ARRAY_BUFFER,0,frame.points);
      gl.enableVertexAttribArray(position);gl.vertexAttribPointer(position,3,gl.FLOAT,false,0,0);
      gl.bindBuffer(gl.ARRAY_BUFFER,colors);gl.bufferSubData(gl.ARRAY_BUFFER,0,frame.rgb);
      gl.enableVertexAttribArray(color);gl.vertexAttribPointer(color,3,gl.UNSIGNED_BYTE,true,0,0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,elements);gl.drawElements(gl.TRIANGLES,indices.length,gl.UNSIGNED_SHORT,0);
    },
    destroy() { [positions,colors,elements].forEach(buf=>gl.deleteBuffer(buf));gl.deleteProgram(program); },
  };
}

// Context loss or disabled WebGL still uses the identical 3D mesh and lights.
// A software depth buffer prevents indicators behind opaque bodywork shining through.
function softwareSurface(ctx,indices) {
  // Finish one strip at a time so even a tall panel only needs 64 rows of
  // image and depth storage. Triangles retain the mesh draw order in every strip.
  const stripHeight=64;
  let pixels, depth;
  function paintStrip(width,firstRow,lastRow,{points,rgb}) {
    const output=pixels.data;
    output.fill(0);depth.fill(-Infinity);
    for(let t=0;t<indices.length;t+=3) {
      const i=indices[t]*3,j=indices[t+1]*3,k=indices[t+2]*3;
      const y=points[i+1],y1=points[j+1],y2=points[k+1];
      const y0=Math.max(0,Math.ceil(Math.min(y,y1,y2)-.5));
      const yMax=Math.min(lastRow,Math.floor(Math.max(y,y1,y2)-.5));
      if (y0>yMax || yMax<firstRow) continue;
      const x=points[i],x1=points[j],x2=points[k];
      const det=(y1-y2)*(x-x2)+(x2-x1)*(y-y2);
      if (Math.abs(det)<.015) continue;
      const x0=Math.max(0,Math.ceil(Math.min(x,x1,x2)-.5)), xMax=Math.min(width-1,Math.floor(Math.max(x,x1,x2)-.5));
      const ax=(y1-y2)/det,bx=(y2-y)/det,ay=(x2-x1)/det,by=(x-x2)/det;
      let wa=ax*(x0+.5-x2)+ay*(y0+.5-y2),wb=bx*(x0+.5-x2)+by*(y0+.5-y2);
      // Preserve the accumulator rounding used by the unbroken scanline.
      for(let yy=y0;yy<firstRow;yy++) { wa+=ay;wb+=by; }
      for(let yy=Math.max(y0,firstRow);yy<=yMax;yy++,wa+=ay,wb+=by) {
        let aa=wa,bb=wb,px=(yy-firstRow)*width+x0;
        for(let xx=x0;xx<=xMax;xx++,px++,aa+=ax,bb+=bx) {
          const cc=1-aa-bb;
          if(aa<0||bb<0||cc<0) continue;
          const z=aa*points[i+2]+bb*points[j+2]+cc*points[k+2];
          if(z<=depth[px]) continue;
          depth[px]=z;
          for(let channel=0;channel<3;channel++) output[4*px+channel]=aa*rgb[i+channel]+bb*rgb[j+channel]+cc*rgb[k+channel];
          output[4*px+3]=255;
        }
      }
    }
    ctx.putImageData(pixels,0,firstRow,0,0,width,lastRow-firstRow+1);
  }
  return {
    paint(width,height,frame) {
      const rows=Math.min(height,stripHeight);
      if (!pixels || pixels.width!==width || pixels.height!==rows) {
        pixels=ctx.createImageData(width,rows);depth=new Float32Array(width*rows);
      }
      for(let y=0;y<height;y+=rows) paintStrip(width,y,Math.min(y+rows,height)-1,frame);
    },
    destroy() { pixels=null;depth=null; },
  };
}

export function createParkedCar(canvas,{onReady,onError}={}) {
  const ctx=canvas.getContext('2d'), doc=canvas.ownerDocument, abort=new AbortController();
  const hardware=doc.createElement('canvas');
  let mesh, frame, gpu=null, cpu=null, closed=false, state=DEFAULT;
  function render() {
    if (!mesh || closed || !ctx || !canvas.clientWidth || !canvas.clientHeight) return;
    const dpr=Math.min(devicePixelRatio||1,2,gpu ? 1300/canvas.clientWidth : 670/canvas.clientWidth);
    const w=Math.max(1,Math.round(canvas.clientWidth*dpr)), h=Math.max(1,Math.round(canvas.clientHeight*dpr));
    if(canvas.width!==w||canvas.height!==h) {canvas.width=w;canvas.height=h;}
    const project=prepareFrame(mesh,state,w,h,frame);
    if (gpu) {
      if (hardware.width!==w || hardware.height!==h) {hardware.width=w;hardware.height=h;}
      ctx.clearRect(0,0,w,h);shadows(ctx,project,state.theme==='dark');
      gpu.paint(w,h,frame);ctx.drawImage(hardware,0,0);
    } else {
      cpu ??= softwareSurface(ctx,mesh.indices);
      cpu.paint(w,h,frame);
      ctx.save();ctx.globalCompositeOperation='destination-over';
      shadows(ctx,project,state.theme==='dark',true);ctx.restore();
    }
    canvas.dataset.backend=gpu ? 'webgl' : 'software';
  }
  function rebuildGpu() {
    if (!mesh || closed) return;
    try { gpu=gpuSurface(hardware,mesh.indices,frame); } catch { gpu=null; }
    if (gpu) { cpu?.destroy();cpu=null; }
    render();
  }
  hardware.addEventListener('webglcontextlost',event=>{ event.preventDefault();gpu=null;render(); },{signal:abort.signal});
  hardware.addEventListener('webglcontextrestored',rebuildGpu,{signal:abort.signal});
  const ready=fetch(new URL('./parked-car.bin', import.meta.url),{signal:abort.signal}).then(async response=>{
    if(!response.ok) throw Error('Unable to load the EV6 mesh');
    const data=await response.arrayBuffer();
    if(closed) return false;
    if(!ctx) throw Error('Canvas unavailable');
    mesh=decodeMesh(data);
    frame={points:new Float32Array(mesh.count*3),rgb:new Uint8Array(mesh.count*3)};
    rebuildGpu();onReady?.();return true;
  }).catch(err=>{ if(!closed) onError?.(err);return false; });
  return {
    ready,
    draw(next) { state={...DEFAULT,...next};render(); },
    destroy() {
      closed=true;abort.abort();cpu?.destroy();gpu?.destroy();
      if (gpu) hardware.getContext('webgl').getExtension('WEBGL_lose_context')?.loseContext();
      gpu=null;cpu=null;mesh=null;frame=null;
      hardware.width=hardware.height=1;
      canvas.width=canvas.height=1;
      delete canvas.dataset.backend;
    },
  };
}
