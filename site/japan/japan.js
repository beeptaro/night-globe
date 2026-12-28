/* SIGNAL ROOM 国内ニュース版 — 日本地図から主要都市へ降り、見出しを読み上げて次の都市へ移る。素のWebGL2で描く。
   街 = data/<都市>.json（箱だけの軽いデータ。着く直前に読み、離れたら捨てる） / 見出し = jpnews.json / 都市の一覧 = cities.json */
{
const $=i=>document.getElementById(i),TAU=Math.PI*2,D2R=Math.PI/180;
const Q=new URLSearchParams(location.search),SAVER=Q.has('saver'),TEST=Q.has('test');
const reduce=matchMedia('(prefers-reduced-motion:reduce)').matches;
const cl=(x,a=0,b=1)=>Math.min(b,Math.max(a,x)),mix=(a,b,t)=>a+(b-a)*t,ss=(a,b,x)=>{x=cl((x-a)/(b-a));return x*x*(3-2*x)},ease=x=>x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2;
const cv=$('gl'),gl=cv.getContext('webgl2',{antialias:false,alpha:false,powerPreference:'high-performance'});
if(!gl){$('stS').textContent='このブラウザでは3D表示（WebGL2）が使えません';throw new Error('no webgl2')}

/* ---------- シェーダ ---------- */
const COMMON=`#version 300 es
precision highp float;
uniform mat4 uM;uniform vec3 uE,uP,uH,uB;uniform vec2 uR;uniform float uT,uWave,uGrow,uMark,uScan,uPx;
float grow(float d){float x=clamp((uGrow-d)/260.,0.,1.);return 1.-pow(1.-x,3.);}
float wave(float d){float x=(uWave-d);return x<0.?exp(x*x*-.004):exp(-x/60.);}
`;
const FACE_V=COMMON+`
layout(location=0) in vec4 p;layout(location=1) in vec4 q; // p=x,y,z,屋根高(dm) q=向き,壁に沿った距離,中心距離,目印
out vec3 W;out vec2 U;flat out vec4 F;
void main(){float g=grow(q.z*.1);W=vec3(p.xy*.1,p.z*.1*g);U=vec2(q.y*.1,p.z*.1);F=vec4(q.x*.0001,p.w*.1,q.z*.1,q.w);gl_Position=g<=0.?vec4(2.,2.,2.,1.):uM*vec4(W,1.);}`;
const FACE_F=COMMON+`
in vec3 W;in vec2 U;flat in vec4 F;out vec4 o;
float h2(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
void main(){
  bool roof=F.x>3.17;float cd=distance(W,uE),d=length(W.xy),hs=smoothstep(8.,190.,U.y);
  float on=F.w>.5&&abs(F.w-uMark)<.5?1.:0.;
  float L=roof?.55:.28+.42*abs(cos(F.x-.7));
  vec3 c=uB+uP*(.018+.05*L+.085*hs*L);
  if(!roof){
    vec2 w=vec2(U.x/3.4,U.y/3.7),fw=fwidth(w);float aa=1.-smoothstep(.28,.75,max(fw.x,fw.y));
    vec2 id=floor(w),f=fract(w);float r=h2(id+floor(F.x*37.)+F.y);
    float lit=step(.7,r)*(.35+.65*h2(id.yx+7.));lit*=.75+.25*sin(uT*.4*(1.+r)+r*40.);
    float m=smoothstep(.12,.12+fw.x,f.x)*smoothstep(.88,.88-fw.x,f.x)*smoothstep(.3,.3+fw.y,f.y)*smoothstep(.82,.82-fw.y,f.y);
    float tall=smoothstep(14.,40.,F.y);
    c+=uP*tall*mix(.045,lit*m*.42,aa);
    c+=mix(uP,uH,.6)*on*(.10+.16*m*aa);
  }else c+=mix(uP,uH,.6)*on*.2;
  c+=uH*on*exp(-abs(W.z-uScan)*.35)*(roof?.12:.8);
  c+=uP*wave(d)*(roof?.20:.13)*step(1.,uWave);
  float fd=max(0.,cd-uE.z*.85),fog=1.-exp(-fd*fd/(4400.*4400.));fog=max(fog,smoothstep(950.,1300.,F.z)*.75);
  o=vec4(mix(c,uB,fog),1.);
}`;
const LINE_V=COMMON+`
layout(location=0) in vec2 c;layout(location=1) in vec4 a;layout(location=2) in vec4 b; // a=x0,y0,z0,x1 b=y1,z1,中心距離,目印*4+種類
out float A;out float S;flat out float K;
void main(){
  float d=b.z*.1,g=grow(d);K=floor(b.w/4.);float kind=b.w-K*4.;
  vec3 p0=vec3(a.xy,a.z*g)*.1,p1=vec3(a.w,b.x,b.y*g)*.1;
  vec4 A0=uM*vec4(p0,1.),A1=uM*vec4(p1,1.);
  if(g<=0.||A0.w<3.||A1.w<3.){gl_Position=vec4(2.,2.,2.,1.);A=0.;S=0.;return;}
  vec2 s0=A0.xy/A0.w*uR,s1=A1.xy/A1.w*uR,t=s1-s0;float len=length(t);t=len>1e-4?t/len:vec2(1.,0.);
  vec4 P=c.x<.5?A0:A1;vec3 w=c.x<.5?p0:p1;
  float on=K>.5&&abs(K-uMark)<.5?1.:0.,cd=distance(w,uE);
  float hw=(on>.5?1.0:.62)*uPx+1.;S=c.y*hw;
  P.xy+=vec2(-t.y,t.x)*S/uR*P.w;P.z-=.00006*P.w+ .02;
  gl_Position=P;
  float top=max(a.z,b.y)*.1,tall=smoothstep(6.,70.,top);
  A=mix(.20,.95,tall)*(kind>.5?.8:1.)*clamp(900./max(1.,cd-uE.z*.7),.16,1.25)*clamp(len/(5.*uPx),.12,1.);
  float fd=max(0.,cd-uE.z*.85);A*=exp(-fd*fd/(4000.*4000.))*(1.-.8*smoothstep(950.,1300.,d));
  A+=wave(length(w.xy))*.34*step(1.,uWave)*mix(.35,1.,tall);A*=clamp(uR.x/uPx/520.,.5,1.);
  A+=(1.-smoothstep(0.,.9,g))*.5;
  A=mix(uMark>.5?A*.6:A,1.5,on);
}`;
const LINE_F=COMMON+`
in float A;in float S;flat in float K;out vec4 o;
void main(){float on=K>.5&&abs(K-uMark)<.5?1.:0.,hw=(on>.5?1.0:.62)*uPx;
  float a=clamp(hw+.5-abs(S),0.,1.)*A;o=vec4(mix(uP,uH,on)*a,a*.6);}`;
const GRD_V=COMMON+`layout(location=0) in vec2 c;out vec2 W;void main(){W=c*4200.;gl_Position=uM*vec4(W,0.,1.);}`;
const GRD_F=COMMON+`in vec2 W;out vec4 o;
float ln(float x,float w){float f=abs(fract(x-.5)-.5),d=fwidth(x);return (1.-smoothstep(d*w,d*(w+1.),f))*(1.-smoothstep(.12,.45,d));}
void main(){float d=length(W),cd=distance(vec3(W,0.),uE);
  float g=max(ln(W.x/100.,.3),ln(W.y/100.,.3))*.09+max(ln(W.x/500.,.5),ln(W.y/500.,.5))*.17;
  float rg=ln(d/400.,.6)*.3*step(200.,d)*step(d,1400.);
  float an=atan(W.x,W.y)/6.2831853*72.;float tk=ln(an,.6)*step(1330.,d)*step(d,1365.);
  vec3 c=uB+uP*(g*(1.-smoothstep(1400.,3600.,d))+rg+tk*.55+.022*(1.-smoothstep(0.,1400.,d)));
  c+=uP*wave(d)*.22*step(1.,uWave)*step(d,1400.);
  float fd=max(0.,cd-uE.z*.85),fog=1.-exp(-fd*fd/(5000.*5000.));o=vec4(mix(c,uB,fog),1.);}`;
const GLB_V=COMMON+`
layout(location=0) in vec2 c;layout(location=1) in vec3 a;layout(location=2) in vec4 b;out float A;out float S;flat out float K;
void main(){K=0.;vec4 A0=uM*vec4(a,1.),A1=uM*vec4(b.xyz,1.);vec3 w=c.x<.5?a:b.xyz;float v=dot(w,uE)-1.;
  if(A0.w<.0001||A1.w<.0001||v<0.){gl_Position=vec4(2.,2.,2.,1.);A=0.;S=0.;return;}
  vec2 s0=A0.xy/A0.w*uR,s1=A1.xy/A1.w*uR,t=s1-s0;float l=length(t);t=l>1e-5?t/l:vec2(1.,0.);
  vec4 P=c.x<.5?A0:A1;S=c.y*(.62*uPx+1.);P.xy+=vec2(-t.y,t.x)*S/uR*P.w;P.z=0.;gl_Position=P;
  A=b.w*smoothstep(0.,.25,v/(length(uE)-1.)*1.6);}`;
const QUAD_V=`#version 300 es
layout(location=0) in vec2 c;out vec2 v;void main(){v=c*.5+.5;gl_Position=vec4(c,0.,1.);}`;
const DISC_F=`#version 300 es
precision highp float;in vec2 v;out vec4 o;uniform vec2 uR,uO;uniform float uD,uF;uniform vec3 uP,uB;
void main(){vec2 n=(v*2.-1.-uO)*vec2(uR.x/uR.y,1.)*uF;vec3 r=normalize(vec3(n,-1.));float b=dot(vec3(0,0,uD),r),k=uD*uD-1.,q=b*b-k;
  float e=sqrt(max(0.,uD*uD-b*b));vec3 c=uB;
  if(q>0.){float t=-b-sqrt(q);vec3 p=vec3(0,0,uD)+r*t;c+=uP*(.025+.13*pow(1.-max(0.,p.z),3.));}
  else c+=uP*.20*exp(-(e-1.)*16.);
  o=vec4(c,1.);}`;
const BLUR_F=`#version 300 es
precision highp float;in vec2 v;out vec4 o;uniform sampler2D t;uniform vec2 d;uniform float k;
void main(){vec3 s=vec3(0);float w[5]=float[](.227,.194,.121,.054,.016);
for(int i=-4;i<=4;i++){vec3 c=texture(t,v+d*float(i)).rgb;if(k>0.)c*=smoothstep(k,k+.35,max(c.r,max(c.g,c.b)));s+=c*w[abs(i)];}o=vec4(s,1.);}`;
const POST_F=`#version 300 es
precision highp float;in vec2 v;out vec4 o;uniform sampler2D t,b1,b2;uniform float g,T;
float h(float x){return fract(sin(x*91.7)*4373.1);}
void main(){vec2 u=v;if(g>0.){float r=floor(v.y*46.);u.x+=(h(r+floor(T*22.))-.5)*.16*g*step(.45,h(r*3.1+floor(T*13.)));}
  vec3 c=texture(t,u).rgb+texture(b1,u).rgb*.55+texture(b2,u).rgb*.6;
  c+=(h(dot(gl_FragCoord.xy,vec2(.013,.071))+fract(T))-.5)*.012;o=vec4(c*(1.+g*.6),1.);}`;
function prog(v,f){const p=gl.createProgram();for(const [t,s] of [[gl.VERTEX_SHADER,v],[gl.FRAGMENT_SHADER,f]]){const x=gl.createShader(t);gl.shaderSource(x,s);gl.compileShader(x);if(!gl.getShaderParameter(x,gl.COMPILE_STATUS))throw new Error(gl.getShaderInfoLog(x));gl.attachShader(p,x)}
  gl.linkProgram(p);if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw new Error(gl.getProgramInfoLog(p));const u={};for(let i=0,n=gl.getProgramParameter(p,gl.ACTIVE_UNIFORMS);i<n;i++){const q=gl.getActiveUniform(p,i).name;u[q]=gl.getUniformLocation(p,q)}return{p,u}}
const PF=prog(FACE_V,FACE_F),PL=prog(LINE_V,LINE_F),PG=prog(GRD_V,GRD_F),PS=prog(GLB_V,LINE_F),PD=prog(QUAD_V,DISC_F),PB=prog(QUAD_V,BLUR_F),PO=prog(QUAD_V,POST_F);
const buf=(d,t=gl.ARRAY_BUFFER)=>{const b=gl.createBuffer();gl.bindBuffer(t,b);gl.bufferData(t,d,gl.STATIC_DRAW);return b};
const quadB=buf(new Float32Array([-1,-1,1,-1,-1,1,1,1])),segB=buf(new Float32Array([0,-1,1,-1,0,1,1,1]));
const vao=f=>{const v=gl.createVertexArray();gl.bindVertexArray(v);f();gl.bindVertexArray(null);return v};
const at=(l,n,ty,st,of,dv=0)=>{gl.enableVertexAttribArray(l);gl.vertexAttribPointer(l,n,ty,false,st,of);gl.vertexAttribDivisor(l,dv)};
const QV=vao(()=>{gl.bindBuffer(gl.ARRAY_BUFFER,quadB);at(0,2,gl.FLOAT,0,0)});

/* ---------- 描画先（MSAA → にじみ → 合成） ---------- */
let W=0,H=0,dpr=1,scale=1,RT=null;
function size(){
  const cw=innerWidth,ch=innerHeight;dpr=Math.min(devicePixelRatio||1,2)*scale;const cap=Math.sqrt(6.2e6/(cw*ch*dpr*dpr));if(cap<1)dpr*=cap;
  W=Math.max(2,Math.round(cw*dpr));H=Math.max(2,Math.round(ch*dpr));cv.width=W;cv.height=H;
  if(RT){for(const x of RT.tx){gl.deleteTexture(x.t);gl.deleteFramebuffer(x.f)}gl.deleteRenderbuffer(RT.c);gl.deleteRenderbuffer(RT.d);gl.deleteFramebuffer(RT.f)}
  const T=(w,h)=>{const t=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,t);gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA8,w,h,0,gl.RGBA,gl.UNSIGNED_BYTE,null);for(const[k,v]of[[gl.TEXTURE_MIN_FILTER,gl.LINEAR],[gl.TEXTURE_MAG_FILTER,gl.LINEAR],[gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE],[gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE]])gl.texParameteri(gl.TEXTURE_2D,k,v);
    const f=gl.createFramebuffer();gl.bindFramebuffer(gl.FRAMEBUFFER,f);gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,t,0);return{t,f,w,h}};
  const q=n=>[Math.max(1,W>>n),Math.max(1,H>>n)],n=Math.min(4,gl.getParameter(gl.MAX_SAMPLES));
  const c=gl.createRenderbuffer(),d=gl.createRenderbuffer(),f=gl.createFramebuffer();
  gl.bindRenderbuffer(gl.RENDERBUFFER,c);gl.renderbufferStorageMultisample(gl.RENDERBUFFER,n,gl.RGBA8,W,H);
  gl.bindRenderbuffer(gl.RENDERBUFFER,d);gl.renderbufferStorageMultisample(gl.RENDERBUFFER,n,gl.DEPTH_COMPONENT24,W,H);
  gl.bindFramebuffer(gl.FRAMEBUFFER,f);gl.framebufferRenderbuffer(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.RENDERBUFFER,c);gl.framebufferRenderbuffer(gl.FRAMEBUFFER,gl.DEPTH_ATTACHMENT,gl.RENDERBUFFER,d);
  RT={c,d,f,tx:[T(W,H),T(...q(2)),T(...q(2)),T(...q(4)),T(...q(4))]};
}

/* ---------- 街のデータ → 面と線 ---------- */
const i16=b=>{const s=atob(b),u=new Uint8Array(s.length);for(let i=0;i<s.length;i++)u[i]=s.charCodeAt(i);return new Int16Array(u.buffer)};
const GN=420,GS=8,HG=new Float32Array(GN*GN);/* 8m格子の建物高（見通し計算用） */
let CITY=null,GLOBE=null,MARKS=[];
function rasterize(f,n,z){let a=1e9,b=-1e9,c=1e9,d=-1e9;for(let k=0;k<n;k++){const x=f[k*2]/10,y=f[k*2+1]/10;a=Math.min(a,x);b=Math.max(b,x);c=Math.min(c,y);d=Math.max(d,y)}
  const g=v=>Math.floor(v/GS+GN/2);for(let j=Math.max(0,g(c));j<=Math.min(GN-1,g(d));j++)for(let i=Math.max(0,g(a));i<=Math.min(GN-1,g(b));i++){
    const x=(i+.5-GN/2)*GS*10,y=(j+.5-GN/2)*GS*10;let q=false;for(let k=0,l=n-1;k<n;l=k++){const yk=f[k*2+1],yl=f[l*2+1];if(yk>y!==yl>y&&x<(f[l*2]-f[k*2])*(y-yk)/(yl-yk)+f[k*2])q=!q}
    if(q&&z>HG[j*GN+i])HG[j*GN+i]=z}}
/* 目標がどれだけ見えるか 0〜1 */
function sight(m,c){const e=eyeOf(c),rad=Math.sqrt(m.a)*.6;let ok=0,n=0;for(const k of[.25,.5,.75,.95])for(const o of[-.6,0,.6]){n++;
    const tx=m.x+Math.cos(c.az)*rad*o,ty=m.y-Math.sin(c.az)*rad*o,tz=m.h*k,dx=e[0]-tx,dy=e[1]-ty,dz=e[2]-tz,L=Math.hypot(dx,dy);let hit=false;
    for(let s=rad+GS;s<L+60;s+=GS*.8){const u=Math.min(1,s/L),i=Math.floor((tx+dx*s/L)/GS+GN/2),j=Math.floor((ty+dy*s/L)/GS+GN/2);if(i<0||j<0||i>=GN||j>=GN)break;if(HG[j*GN+i]>tz+dz*u-(s>L-60?30:0)){hit=true;break}}
    if(!hit)ok+=k>.4?1:.5;}return ok/n}
function bestView(m,dist){let b=null;for(const el of[21,26,32,39,47])for(let az=0;az<360;az+=12)for(const dir of[1,-1]){let q=0;for(const t of[3,8,13])q+=sight(m,cam(m.x,m.y,m.h*.46,az+dir*t*3.1,el,dist-t*4));
    q=q/3-(el-21)*.007;if(!b||q>b.q+1e-6)b={q,az,el,dir}}return b}
function dropCity(){if(!CITY)return;gl.deleteVertexArray(CITY.f);gl.deleteVertexArray(CITY.l);CITY.B.forEach(b=>gl.deleteBuffer(b));CITY=null}
function buildCity(j){
  dropCity();HG.fill(0);const B=[];const hd=i16(j.head),pt=i16(j.pts),np=pt.length/2;
  const V=new Int16Array(np*8*5+64),I=new Uint32Array(np*9),S=new Int16Array(np*8*2);let v=0,n=0,s=0,o=0;
  for(let i=0;i<hd.length;){
    const z=hd[i],mk=hd[i+1],nr=hd[i+2],len=hd.subarray(i+3,i+3+nr);i+=3+nr;
    let tot=0,cx=0,cy=0;for(const l of len)tot+=l;for(let k=0;k<len[0];k++){cx+=pt[(o+k)*2];cy+=pt[(o+k)*2+1]}
    const cd=Math.min(32000,Math.hypot(cx,cy)/len[0]);
    const flat=Array.from(pt.subarray(o*2,(o+tot)*2)),holes=[];let a=0;for(let r=0;r<nr-1;r++){a+=len[r];holes.push(a)}
    rasterize(flat,len[0],z*.1);
    const b0=v/8;for(let k=0;k<tot;k++){V.set([flat[k*2],flat[k*2+1],z,z,32000,0,cd,mk],v);v+=8}
    const tri=earcut(flat,holes);for(let k=0;k<tri.length;k+=3){const[p,q,r]=[tri[k],tri[k+1],tri[k+2]];const ar=(flat[q*2]-flat[p*2])*(flat[r*2+1]-flat[p*2+1])-(flat[q*2+1]-flat[p*2+1])*(flat[r*2]-flat[p*2]);I[n++]=b0+p;I[n++]=b0+(ar>0?q:r);I[n++]=b0+(ar>0?r:q)}
    for(let r=0,st=0;r<nr;st+=len[r],r++){let u=0;const L=len[r];
      for(let k=0;k<L;k++){
        const p=(st+k)*2,q=(st+(k+1)%L)*2,w=(st+(k+L-1)%L)*2,x0=flat[p],y0=flat[p+1],x1=flat[q],y1=flat[q+1],dx=x1-x0,dy=y1-y0,l=Math.hypot(dx,dy);
        const an=Math.atan2(-dx,dy)*10000,u0=u%30000,b=v/8;u+=l;const u1=u0+Math.min(l,2700);
        V.set([x0,y0,0,z,an,u0,cd,mk, x1,y1,0,z,an,u1,cd,mk, x0,y0,z,z,an,u0,cd,mk, x1,y1,z,z,an,u1,cd,mk],v);v+=32;
        I[n++]=b;I[n++]=b+1;I[n++]=b+3;I[n++]=b;I[n++]=b+3;I[n++]=b+2;
        if(l>4){S.set([x0,y0,z,x1,y1,z,cd,mk*4],s);s+=8}
        const ex=x0-flat[w],ey=y0-flat[w+1],cr=Math.abs(ex*dy-ey*dx)/((Math.hypot(ex,ey)*l)||1);
        if(cr>.42&&z>25){S.set([x0,y0,0,x0,y0,z,cd,mk*4+1],s);s+=8}
      }}
    o+=tot;
  }
  const f=vao(()=>{B.push(buf(V.subarray(0,v)));at(0,4,gl.SHORT,16,0);at(1,4,gl.SHORT,16,8);B.push(buf(I.subarray(0,n),gl.ELEMENT_ARRAY_BUFFER))});
  const l=vao(()=>{gl.bindBuffer(gl.ARRAY_BUFFER,segB);at(0,2,gl.FLOAT,0,0);B.push(buf(S.subarray(0,s)));at(1,4,gl.SHORT,16,0,1);at(2,4,gl.SHORT,16,8,1)});
  CITY={id:j.meta.id,f,n,l,s:s/8,B,meta:j.meta};MARKS=j.marks;
}
const sph=(lo,la,r=1)=>{lo*=D2R;la*=D2R;return[r*Math.cos(la)*Math.cos(lo),r*Math.cos(la)*Math.sin(lo),r*Math.sin(la)]};
function buildGlobe(ls){
  const o=[],seg=(a,b,al)=>o.push(...a,...b,al);
  const put=(ls,al)=>{for(const l of ls)for(let i=2;i<l.length;i+=2){if(Math.abs(l[i]-l[i-2])>20)continue;seg(sph(l[i-2],l[i-1]),sph(l[i],l[i+1]),al)}};
  put(ls.coast,1);put(ls.pref,.3);put(ls.world,.4);
  for(let lo=-180;lo<180;lo+=15)for(let la=-75;la<75;la+=3)seg(sph(lo,la),sph(lo,la+3),.12);
  for(let la=-75;la<=75;la+=15)for(let lo=-180;lo<180;lo+=3)seg(sph(lo,la),sph(lo+3,la),la?.12:.2);
  const a=new Float32Array(o);GLOBE={n:a.length/7,l:vao(()=>{gl.bindBuffer(gl.ARRAY_BUFFER,segB);at(0,2,gl.FLOAT,0,0);buf(a);at(1,3,gl.FLOAT,28,0,1);at(2,4,gl.FLOAT,28,12,1)})};
}

/* ---------- カメラ ---------- */
const mul=(a,b)=>{const r=new Float32Array(16);for(let i=0;i<4;i++)for(let j=0;j<4;j++)r[j*4+i]=a[i]*b[j*4]+a[4+i]*b[j*4+1]+a[8+i]*b[j*4+2]+a[12+i]*b[j*4+3];return r};
const nrm=a=>{const l=Math.hypot(...a);return a.map(x=>x/l)},crs=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]],dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const TF=Math.tan(17*D2R);let offX=0,offY=0;
function viewProj(e,t,up,n,f){
  const z=nrm([e[0]-t[0],e[1]-t[1],e[2]-t[2]]),x=nrm(crs(up,z)),y=crs(z,x),fv=TF*Math.max(1,.95*H/W);
  const V=[x[0],y[0],z[0],0,x[1],y[1],z[1],0,x[2],y[2],z[2],0,-dot(x,e),-dot(y,e),-dot(z,e),1];
  return mul([1/fv*H/W,0,0,0,0,1/fv,0,0,-offX,-offY,(f+n)/(n-f),-1,0,0,2*f*n/(n-f),0],V);
}
const eyeOf=c=>[c.x+c.d*Math.cos(c.el)*Math.sin(c.az),c.y+c.d*Math.cos(c.el)*Math.cos(c.az),c.z+c.d*Math.sin(c.el)];
const cam=(x,y,z,az,el,d)=>({x,y,z,az:az*D2R,el:el*D2R,d});
function blend(a,b,k){let da=(b.az-a.az)%TAU;if(da>Math.PI)da-=TAU;if(da<-Math.PI)da+=TAU;const far=Math.hypot(a.x-b.x,a.y-b.y);
  return{x:mix(a.x,b.x,k),y:mix(a.y,b.y,k),z:mix(a.z,b.z,k),az:a.az+da*k,el:mix(a.el,b.el,k)+Math.sin(k*Math.PI)*.08,d:Math.exp(mix(Math.log(a.d),Math.log(b.d),k))+Math.sin(k*Math.PI)*far*.35}}

/* ---------- 都市と見出し ---------- */
const JAPAN={lo:136.6,la:36.3,D:1.56},SPACE={lo:75,la:22,D:3.7},LOW=1.0055,REGION=1.05;
let LIST=[],NEWS={},SAMPLE=false,UPD=null,ci=-1,cur=null,from=SPACE,P='map',pt=0,T=0,paused=false,glitch=0,growT=99,waveT=0,SHOTS=[],si=0,sT=0,prev=null,user=null,userT=0,story=-1,loading={},first=true;
const stories=c=>(NEWS[c.id]||[]).slice(0,3);
const DUR={story:11,dive:4.6};
const mapLen=()=>first?9:6.2;
function preload(c){if(!c.data||loading[c.id])return;loading[c.id]=fetch(`data/${c.id}.json`).then(r=>{if(!r.ok)throw new Error(r.status);return r.json()}).catch(()=>{delete loading[c.id];return null})}
function pick(i,at){ci=(i+LIST.length)%LIST.length;cur=LIST[ci];preload(cur);if(at)from=at;P='map';pt=0;user=null;prev=null;panel();list()}
const hasCity=()=>CITY&&cur&&CITY.id===cur.id;
const WIDE=(az,d,el)=>t=>cam(0,0,20,az+t*2,el,d-t*9);
function plan(){
  const mk=m=>{const d=Math.max(330,m.h*2.7,Math.sqrt(m.a)*2.9),b=bestView(m,d);return t=>cam(m.x,m.y,m.h*.42,b.az+b.dir*t*2.6,b.el,d-t*4)};
  const over=WIDE;
  const rev=t=>{const k=ease(cl(t/9));return cam(0,mix(40,0,k),mix(0,20,k),180+k*30+t*.6,mix(87.5,28,k),Math.exp(mix(Math.log(5200),Math.log(1500),k)))};
  const ms=[...MARKS].sort((a,b)=>b.h-a.h);SHOTS=[rev,ms[0]?mk(ms[0]):over(140,1300,22),ms[1]?mk(ms[1]):over(320,1200,18)].map((c,i)=>({cam:c,mark:i&&ms[i-1]?MARKS.indexOf(ms[i-1])+1:0}));
}
function gcam(){ // 地球儀側のカメラ
  const L=(a,b,k)=>({lo:mix(a.lo,b.lo,k),la:mix(a.la,b.la,k),D:1+Math.exp(mix(Math.log(a.D-1),Math.log(b.D-1),k))});
  if(P==='map'){const k=ease(cl(pt/(first?6.5:3.4)));return L(from,JAPAN,k)}
  const c={lo:cur.lon,la:cur.lat,D:cur.data?LOW:REGION};
  if(P==='dive'){const k=cl(pt/DUR.dive),g=L(JAPAN,c,ease(k)),h=ss(0,.6,k);g.lo=mix(JAPAN.lo,c.lo,h);g.la=mix(JAPAN.la,c.la,h);return g}
  c.lo+=Math.sin(pt*.1)*.12;c.D=REGION-pt*.0004;return c;
}
async function enter(){
  const c=cur;P='wait';const j=c.data?await(loading[c.id]||(preload(c),loading[c.id])):null;if(cur!==c||P!=='wait')return;
  if(j){if(!hasCity()){buildCity(j);delete loading[c.id]}plan();growT=0;waveT=0;glitch=1;P='city'}else P='region';
  pt=0;si=0;sT=0;prev=null;story=-1;show(0);
}
function leave(){const at={lo:cur.lon,la:cur.lat,D:P==='city'?1.02:REGION};if(P==='city')glitch=1;growT=99;first=false;pick(ci+1,at);let n=LIST[(ci+1)%LIST.length];setTimeout(()=>preload(n),2500)}
function show(i){const n=Math.max(1,stories(cur).length);if(i>=n){leave();return}story=i;if(P==='city'&&i&&SHOTS[i]){if((stories(cur)[i]||{}).inc)SHOTS[i]={cam:WIDE(150+i*85,1450,24),mark:0};/* 事件・事故のときは特定のビルを光らせない */prev={s:SHOTS[si],t:sT};si=i;sT=0;waveT=0}pt=0;panel()}
function curCam(){const s=SHOTS[si];let c=s.cam(sT);if(prev){const k=cl(sT/4.4);if(k<1)c=blend(prev.s.cam(prev.t+sT),c,ease(k));else prev=null}return c}

/* ---------- 文字 ---------- */
const ago=t=>{const m=Math.round((Date.now()-new Date(t))/6e4);return!isFinite(m)?'':m<1?'たった今':m<60?`${m}分前`:m<1440?`${Math.floor(m/60)}時間前`:`${Math.floor(m/1440)}日前`};
let full='',typed=-1;
function panel(){
  const on=P==='city'||P==='region',s=on&&stories(cur)[story],n=cur?stories(cur).length:0;$('dos').classList.toggle('on',on);document.body.classList.toggle('inmap',!on);
  $('stT').textContent=on||P==='dive'||P==='wait'?cur.en:'JAPAN';
  $('stS').textContent=on?`${cur.ja}　${story+1}/${Math.max(1,n)}`:P==='map'?`次の受信地点：${cur.ja}`:`${cur.ja}へ降下中`;
  if(!on)return;
  $('dK').textContent=`${cur.en} DESK`;$('dN').textContent=`${story+1}/${Math.max(1,n)}`;
  full=s?s.t:'この都市の見出しは受信待ちです';typed=-1;$('dM').textContent=s?[s.src,s.first&&ago(s.first)].filter(Boolean).join('　'):'';
  const a=$('dA');a.hidden=!(s&&/^https:\/\//.test(s.u||''));if(!a.hidden)a.href=s.u;
  $('dO').replaceChildren(...stories(cur).map((x,i)=>{const l=document.createElement('li'),b=document.createElement('button');b.textContent=x.t;b.onclick=()=>show(i);if(i===story)l.className='on';l.append(b);return l}));
  $('dD').textContent=P==='region'?'この都市の建物データはまだありません':'';
}
function type(){if(!full)return;const n=reduce?full.length:Math.min(full.length,Math.floor((pt-.5)*22));if(n!==typed&&n>=0){typed=n;$('dT').textContent=full.slice(0,n);$('dG').textContent=full.slice(n)}}
function list(){$('cl').replaceChildren(...LIST.map((c,i)=>{const b=document.createElement('button');b.textContent=c.ja;b.className=(i===ci?'on ':'')+(c.data?'':'no');b.title=c.data?'':'建物データなし（地図のみ）';b.onclick=()=>{const on=P==='city'||P==='region';if(P==='city')glitch=1;first=false;pick(i,on?{lo:cur.lon,la:cur.lat,D:P==='city'?1.02:REGION}:gcam())};return b}))}
const pins=[];
function overlay(M){
  let svg='';const w=innerWidth,h=innerHeight,map=P==='map'||P==='dive'||P==='wait',pj=(x,y,z)=>{const q=M[3]*x+M[7]*y+M[11]*z+M[15];return q<1e-4?null:[((M[0]*x+M[4]*y+M[8]*z+M[12])/q*.5+.5)*w,(.5-(M[1]*x+M[5]*y+M[9]*z+M[13])/q*.5)*h]};
  if(!pins.length)for(const c of LIST){const e=document.createElement('div');e.className='pin';e.textContent=c.ja;$('lbs').append(e);pins.push({c,e,w:e.offsetWidth})}
  const gl2=P!=='city',a=P==='map'?ss(first?4.5:1.8,first?6:3,pt):P==='dive'?1-ss(.1,.4,pt/DUR.dive):0;
  for(const p of pins){const q=gl2&&pj(...sph(p.c.lon,p.c.lat));p.e.style.opacity=q?(p.c===cur&&P==='region'?1:a):0;if(!q||(!a&&P!=='region'))continue;
    const on=p.c===cur,[lx,ly]=P==='region'?[44,-13]:p.c.lab||[12,-13];p.e.classList.toggle('on',on);if(P==='region'&&!on)continue;p.e.style.transform=`translate(${(q[0]+lx).toFixed(1)}px,${(q[1]+ly).toFixed(1)}px)`;
    const o=P==='region'?1:a;svg+=`<circle cx="${q[0]}" cy="${q[1]}" r="${on?5:3.5}" class="${p.c.data?'dt':'dt no'}" opacity="${o}"/>`}
  if(cur&&gl2){const q=pj(...sph(cur.lon,cur.lat)),k=P==='map'?ss(mapLen()-2,mapLen()-1,pt):1;if(q&&k){const R=P==='map'?mix(90,22,k):P==='region'?34:mix(22,54,ss(.3,1,pt/DUR.dive));
    svg+=`<g opacity="${k}"><circle class="rt" cx="${q[0]}" cy="${q[1]}" r="${R}"/>`+[[1,0],[-1,0],[0,1],[0,-1]].map(([x,y])=>`<line x1="${q[0]+x*R*.6}" y1="${q[1]+y*R*.6}" x2="${q[0]+x*(R+16)}" y2="${q[1]+y*(R+16)}"/>`).join('')+'</g>'}}
  const s=P==='city'&&SHOTS[si],m=s&&s.mark&&MARKS[s.mark-1],e=$('mk');let ok=false;
  if(m&&sT>3.2&&!user){const p=pj(m.x,m.y,m.h);if(p&&p[0]>0){ok=true;const x=p[0]+16,y=Math.max(innerWidth>720?16:78,p[1]-52);e.textContent!==m.ja&&(e.textContent=m.ja);e.style.transform=`translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`;svg+=`<line x1="${p[0]}" y1="${p[1]}" x2="${x}" y2="${y+13}"/>`}}
  e.style.opacity=ok?1:0;$('ov').innerHTML=svg;
}

/* ---------- 1コマ ---------- */
let P3=[0,1,0],H3=[1,1,1],B3=[0,0,0];
function colors(){const s=getComputedStyle(document.documentElement),g=n=>s.getPropertyValue(n).split(',').map(x=>x/255);P3=g('--phr');H3=g('--hir');B3=g('--bgr')}
function use(p,M,e){gl.useProgram(p.p);const u=p.u,mk=P==='city'&&SHOTS[si].mark||0,set=(n,f,...v)=>u[n]&&gl[f](u[n],...v);set('uM','uniformMatrix4fv',false,M);set('uE','uniform3fv',e);set('uP','uniform3fv',P3);set('uH','uniform3fv',H3);set('uB','uniform3fv',B3);
  set('uR','uniform2f',W/2,H/2);set('uT','uniform1f',T%3600);set('uPx','uniform1f',Math.max(.8,dpr));set('uGrow','uniform1f',growT*330);set('uWave','uniform1f',reduce||mk?0:(waveT%9)*240);set('uMark','uniform1f',mk);set('uScan','uniform1f',mk?((sT*.2)%1)*(MARKS[mk-1].h+30)-10:-99)}
function draw(){
  const wide=innerWidth>720,on=P==='city'||P==='region',ox=wide?(on?-Math.min(.3,215/innerWidth):.04):0,oy=on&&!wide?.3:0;offX+=(ox-offX)*(TEST?1:.03);offY+=(oy-offY)*(TEST?1:.03);
  gl.bindFramebuffer(gl.FRAMEBUFFER,RT.f);gl.viewport(0,0,W,H);gl.clearColor(...B3,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);let M;
  if(P!=='city'){
    const c=gcam(),e=sph(c.lo,c.la,c.D);M=viewProj(e,[0,0,0],[0,0,1],.001,10);
    gl.disable(gl.DEPTH_TEST);gl.disable(gl.CULL_FACE);gl.disable(gl.BLEND);
    use(PD,M,e);gl.uniform2f(PD.u.uO,offX,offY);gl.uniform1f(PD.u.uD,c.D);gl.uniform1f(PD.u.uF,TF*Math.max(1,.95*H/W));gl.bindVertexArray(QV);gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
    gl.enable(gl.BLEND);gl.blendFunc(gl.ONE,gl.ONE);use(PS,M,e);gl.bindVertexArray(GLOBE.l);gl.drawArraysInstanced(gl.TRIANGLE_STRIP,0,4,GLOBE.n);gl.disable(gl.BLEND);
  }else{
    const c=user||curCam(),e=eyeOf(c);M=viewProj(e,[c.x,c.y,c.z],[0,0,1],Math.max(8,c.d*.03),14000);
    gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);gl.disable(gl.BLEND);gl.disable(gl.CULL_FACE);gl.enable(gl.POLYGON_OFFSET_FILL);gl.polygonOffset(1,2);
    use(PG,M,e);gl.bindVertexArray(QV);gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
    gl.enable(gl.CULL_FACE);gl.cullFace(gl.BACK);use(PF,M,e);gl.bindVertexArray(CITY.f);gl.drawElements(gl.TRIANGLES,CITY.n,gl.UNSIGNED_INT,0);
    gl.disable(gl.CULL_FACE);gl.disable(gl.POLYGON_OFFSET_FILL);gl.enable(gl.BLEND);gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);gl.depthMask(false);
    use(PL,M,e);gl.bindVertexArray(CITY.l);gl.drawArraysInstanced(gl.TRIANGLE_STRIP,0,4,CITY.s);gl.depthMask(true);gl.disable(gl.BLEND);
  }
  overlay(M);type();
  /* 仕上げ */
  const X=RT.tx;gl.disable(gl.DEPTH_TEST);gl.bindFramebuffer(gl.READ_FRAMEBUFFER,RT.f);gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER,X[0].f);gl.blitFramebuffer(0,0,W,H,0,0,W,H,gl.COLOR_BUFFER_BIT,gl.NEAREST);
  gl.bindVertexArray(QV);gl.useProgram(PB.p);
  const bl=(a,b,x,y,k)=>{gl.bindFramebuffer(gl.FRAMEBUFFER,b.f);gl.viewport(0,0,b.w,b.h);gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,a.t);gl.uniform2f(PB.u.d,x/b.w,y/b.h);gl.uniform1f(PB.u.k,k);gl.drawArrays(gl.TRIANGLE_STRIP,0,4)};
  bl(X[0],X[1],1,0,.32);bl(X[1],X[2],0,1,0);bl(X[2],X[3],1,0,0);bl(X[3],X[4],0,1,0);
  gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.viewport(0,0,W,H);gl.useProgram(PO.p);
  [X[0],X[2],X[4]].forEach((x,i)=>{gl.activeTexture(gl.TEXTURE0+i);gl.bindTexture(gl.TEXTURE_2D,x.t)});gl.uniform1i(PO.u.t,0);gl.uniform1i(PO.u.b1,1);gl.uniform1i(PO.u.b2,2);
  gl.uniform1f(PO.u.g,reduce?0:glitch);gl.uniform1f(PO.u.T,T%600);gl.drawArrays(gl.TRIANGLE_STRIP,0,4);gl.activeTexture(gl.TEXTURE0);
  $('gli').style.opacity=reduce?0:(glitch>.75?(glitch-.75)*2.6:0);
}
function step(dt){
  T+=dt;glitch=Math.max(0,glitch-dt*1.7);growT+=dt;
  if(user){userT+=dt;if(userT>9){const c=user;prev={s:{cam:()=>c},t:0};sT=0;user=null}return}
  if(paused||!cur)return;pt+=dt;sT+=dt;waveT+=dt;
  if(P==='map'&&pt>=mapLen()){P='dive';pt=0;panel()}else if(P==='dive'&&pt>=DUR.dive)enter();else if((P==='city'||P==='region')&&pt>=DUR.story)show(story+1);
}
let last=0,slow=0,cnt=0;
function loop(t){requestAnimationFrame(loop);const dt=Math.min(.1,(t-last)/1000||0);last=t;
  if(++cnt>90&&dt<.1){slow=slow*.97+dt*.03;if(slow>.03&&scale>.5){scale*=.82;slow=.016;cnt=0;size()}}   /* 重いときは解像度を下げる */
  step(dt);draw()}

/* ---------- 操作 ---------- */
let idle=0;function wake(){if(SAVER)return;document.body.classList.remove('calm');clearTimeout(idle);idle=setTimeout(()=>document.body.classList.add('calm'),6000)}
const grab=()=>{if(P!=='city')return false;if(!user)user={...curCam()};userT=0;return true},ptr=new Map();let pinch=0;
cv.addEventListener('pointerdown',e=>{if(!grab())return;ptr.set(e.pointerId,[e.clientX,e.clientY]);cv.setPointerCapture(e.pointerId);cv.classList.add('drag')});
cv.addEventListener('pointermove',e=>{const p=ptr.get(e.pointerId);if(!p||!grab())return;const dx=e.clientX-p[0],dy=e.clientY-p[1];ptr.set(e.pointerId,[e.clientX,e.clientY]);
  if(ptr.size===2){const[a,b]=[...ptr.values()],d=Math.hypot(a[0]-b[0],a[1]-b[1]);if(pinch)user.d=cl(user.d*pinch/d,150,4500);pinch=d;return}
  user.az+=dx*.005;user.el=cl(user.el+dy*.004,.07,1.53)});
for(const n of['pointerup','pointercancel'])cv.addEventListener(n,e=>{ptr.delete(e.pointerId);pinch=0;if(!ptr.size)cv.classList.remove('drag')});
cv.addEventListener('wheel',e=>{e.preventDefault();if(grab())user.d=cl(user.d*Math.exp(e.deltaY*.0012),150,4500)},{passive:false});
const TH=['','th-white','th-airport','th-terminal','th-radar','th-led'];let th=0;
function setTh(i,save){th=i;document.documentElement.className=TH[i];colors();if(save)try{localStorage.setItem('city_theme',i)}catch(e){}}
function pause(){paused=!paused;$('bPause').setAttribute('aria-pressed',paused)}
function next(){if(!cur)return;user=null;if(P==='city'||P==='region')show(story+1);else if(P==='map'){P='dive';pt=0;panel()}else if(P==='dive')pt=DUR.dive}
$('bNext').onclick=next;$('bPause').onclick=pause;$('bCol').onclick=()=>setTh((th+1)%TH.length,true);
addEventListener('keydown',e=>{wake();if(/BUTTON|A/.test(e.target.tagName))return;if(e.key===' '){e.preventDefault();pause()}if(e.key==='ArrowRight')next()});
for(const n of['pointermove','pointerdown'])addEventListener(n,wake);
addEventListener('resize',size);
const ck=()=>$('clt').textContent=new Date().toLocaleTimeString('en-GB',{timeZone:'Asia/Tokyo'});ck();setInterval(ck,1000);
cv.addEventListener('webglcontextlost',()=>setTimeout(()=>location.reload(),1500));

/* ---------- 起動 ---------- */
const get=async u=>{const r=await fetch(u);if(!r.ok)throw new Error(u+' '+r.status);return r.json()};
async function news(){try{const j=await get('jpnews.json?'+Math.floor(Date.now()/3e5));NEWS=j.cities||{};SAMPLE=!!j.sample;UPD=j.updated;$('smp').hidden=!SAMPLE}catch(e){console.warn(e)}}
async function start(){
  try{th=+localStorage.getItem('city_theme')||0}catch(e){}setTh(TH[th]===undefined?0:th);size();
  const[c,j]=await Promise.all([get('cities.json'),get('data/japan.json'),news()]);LIST=c.cities;buildGlobe(j);
  document.fonts&&await Promise.race([document.fonts.ready,new Promise(r=>setTimeout(r,1500))]);
  $('btn').hidden=SAVER;if(SAVER)document.body.classList.add('calm');else wake();
  if(reduce){paused=true;$('bPause').setAttribute('aria-pressed',true)}
  pick(0,SPACE);if(reduce)pt=8;setInterval(news,5*6e4);
  if(TEST)window.JPT={async at(id,ph,t,st=0,shot=0){first=false;pick(LIST.findIndex(c=>c.id===id),JAPAN);P=ph;pt=t;if(ph==='city'||ph==='region'){await enter();if(P==='city'){si=shot;sT=t;growT=99;waveT=t}story=st;panel();pt=t}else panel();glitch=0;prev=null;draw();return[P,CITY&&CITY.n/3,CITY&&CITY.s,gl.getError()]},draw,first(t){first=true;pick(0,SPACE);pt=t;draw()}};
  else requestAnimationFrame(loop);
}
start().catch(e=>{console.error(e);$('stS').textContent='データを読み込めませんでした。再読み込みしてください'});
}
