// 日本地図の線: 県境と海岸線（地球地図日本 / jpn-atlas）＋世界の海岸線は粗く（Natural Earth 1:1.1億）
import fs from 'fs';import {createRequire} from 'module';const rq=createRequire(process.cwd()+'/');
const t=rq('topojson-client');const {geoAzimuthalEqualArea}=await import(process.cwd()+'/node_modules/d3-geo/src/index.js');
const P=geoAzimuthalEqualArea().center([138.5,35.7]).rotate([-138.5,-35.7]).scale(1700).translate([2500,-1930]);
const j=JSON.parse(fs.readFileSync('/tmp/package/japan/japan.json')),o=j.objects.prefectures,out={coast:[],pref:[],world:[]};
const simp=(l,e)=>{if(l.length<3)return l;const a=l[0],b=l[l.length-1];let m=0,k=0;const dx=b[0]-a[0],dy=b[1]-a[1],L=Math.hypot(dx,dy);for(let i=1;i<l.length-1;i++){const d=L<1e-9?Math.hypot(l[i][0]-a[0],l[i][1]-a[1]):Math.abs((l[i][0]-a[0])*dy-(l[i][1]-a[1])*dx)/L;if(d>m){m=d;k=i}}return m>e?simp(l.slice(0,k+1),e).slice(0,-1).concat(simp(l.slice(k),e)):[a,b]};
const add=(m,dst,e)=>{for(const l of m.coordinates){const g=l.map(p=>P.invert(p));let w=0;for(let i=1;i<g.length;i++)w+=Math.hypot(g[i][0]-g[i-1][0],g[i][1]-g[i-1][1]);if(w<.09)continue;const s=simp(g,e);if(s.length>1)dst.push(s.flatMap(p=>[+p[0].toFixed(3),+p[1].toFixed(3)]))}};
add(t.mesh(j,o,(a,b)=>a===b),out.coast,.004);add(t.mesh(j,o,(a,b)=>a!==b),out.pref,.006);
const w=JSON.parse(fs.readFileSync('package/land-110m.json')),inJ=([x,y])=>x>128.3&&x<146.5&&y>30&&y<45.8&&!(x<130.2&&y>34.6)&&!(x>141.5&&y>45.6)&&!(x<139&&y>41);
for(const l of t.mesh(w,w.objects.land).coordinates){let c=[];for(const p of l){if(!inJ(p))c.push(+p[0].toFixed(2),+p[1].toFixed(2));else{if(c.length>3)out.world.push(c);c=[]}}if(c.length>3)out.world.push(c)}
const all=out.coast.flat(),xs=all.filter((_,i)=>i%2==0),ys=all.filter((_,i)=>i%2);
console.log('範囲',Math.min(...xs),Math.max(...xs),Math.min(...ys),Math.max(...ys),Object.entries(out).map(([k,v])=>[k,v.length,v.reduce((a,b)=>a+b.length/2,0)]));
fs.writeFileSync(process.argv[2],JSON.stringify(out));
