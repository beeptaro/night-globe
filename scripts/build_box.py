#!/usr/bin/env python3
"""都市の中心部を、積み木の箱だけの軽いデータに変換する。
  python3 tools/build_box.py <都市id>        # cities.json の設定を使う
元データ: src が "glb"(yukkygtr-blip/plateau-city-glb の engine zip) か "mvt"(indigo-lab/plateau-lod2-mvt) か "pmtiles"
"""
import sys,os,math,json,base64,struct,zipfile,collections
import numpy as np
from shapely.geometry import Polygon,Point,box,shape
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.strtree import STRtree
DIR=os.environ.get('CITY_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)),'..')   # cities.json と data/ の場所
SRC=os.environ.get('CITY_SRC','/home/claude/src')
C0=40075016.68557849;BIN=4.0          # 屋根の高さをこの幅(m)でまとめる
def merc(la,lo):return (lo+180)/360*C0,(1-math.asinh(math.tan(math.radians(la)))/math.pi)/2*C0

def from_glb(c):
  """三角形 → つながった部品ごとに、上向きの面を高さ別にまとめて箱にする"""
  z=zipfile.ZipFile(f"{SRC}/glb/{c['id']}.zip");la0,lo0=c['lat'],c['lon'];out=[]
  mlat=111132.95-559.85*math.cos(2*math.radians(la0));mlon=111412.88*math.cos(math.radians(la0))-93.5*math.cos(3*math.radians(la0))
  for n in z.namelist():
    if not n.endswith('.glb'):continue
    b=z.read(n);L=struct.unpack('<I',b[12:16])[0];j=json.loads(b[20:20+L]);B=b[28+L:]
    la,lo=j['nodes'][0]['extras']['centre_latlon'];ox,oy=(lo-lo0)*mlon,(la-la0)*mlat
    if math.hypot(ox,oy)>c['r']+800:continue
    def acc(i):
      a=j['accessors'][i];v=j['bufferViews'][a['bufferView']];dt={5126:'<f4',5123:'<u2',5125:'<u4'}[a['componentType']];k={'SCALAR':1,'VEC3':3,'VEC2':2}[a['type']]
      o=v.get('byteOffset',0)+a.get('byteOffset',0);st=v.get('byteStride');w=np.dtype(dt).itemsize*k
      if st and st!=w:return np.lib.stride_tricks.as_strided(np.frombuffer(B,np.uint8,offset=o,count=st*(a['count']-1)+w),(a['count'],w),(st,1)).copy().view(dt).reshape(-1,k)
      return np.frombuffer(B,dt,count=a['count']*k,offset=o).reshape(-1,k)
    for nd in j['nodes']:
      if not nd.get('name','').startswith('buildings'):continue
      P=[];I=[];base=0
      for pr in j['meshes'][nd['mesh']]['primitives']:
        p=acc(pr['attributes']['POSITION']);i=acc(pr['indices']).reshape(-1,3).astype(np.int64);P.append(p);I.append(i+base);base+=len(p)
      P=np.concatenate(P).astype(float);I=np.concatenate(I)
      _,w=np.unique(np.round(P*20).astype(np.int64),axis=0,return_inverse=True);w=w.reshape(-1);T=w[I]
      par=np.arange(w.max()+1)
      from scipy.sparse import coo_matrix;from scipy.sparse.csgraph import connected_components
      e=np.concatenate([T[:,[0,1]],T[:,[1,2]]]);_,lab=connected_components(coo_matrix((np.ones(len(e)),(e[:,0],e[:,1])),shape=(len(par),len(par))),directed=False)
      tl=lab[T[:,0]];V=P[I];N=np.cross(V[:,1]-V[:,0],V[:,2]-V[:,0]);ln=np.linalg.norm(N,axis=1)+1e-12
      gmin=np.full(lab.max()+1,1e9);np.minimum.at(gmin,tl,V[:,:,1].min(1))
      up=(N[:,1]/ln>.35)&(ln>.02);h=V[:,:,1].mean(1)-gmin[tl]
      up&=h>2.2;g=collections.defaultdict(list)
      for t in np.nonzero(up)[0]:g[(tl[t],int(h[t]//BIN))].append(t)
      for (cid,_),ts in g.items():
        ps=[Polygon([(V[t,k,0]+ox,-V[t,k,2]+oy) for k in range(3)]) for t in ts];ar=np.array([p.area for p in ps])
        if ar.sum()<c['amin']:continue
        u=unary_union([p.buffer(.06,join_style=2) for p in ps if p.area>.01]);hh=float((h[ts]*ar).sum()/ar.sum())
        for p in getattr(u,'geoms',[u]):
          if p.area>=c['amin']:out.append((p,hh,(n,nd['name'],int(cid))))
  return out

def from_tiles(c,get,Z,hkey):
  X0,Y0=merc(c['lat'],c['lon']);K=math.cos(math.radians(c['lat']));T=C0/2**Z;r=c['r']/K
  import mapbox_vector_tile as mvt
  parts=collections.defaultdict(list);H={}
  for tx in range(int((X0-r)//T),int((X0+r)//T)+1):
    for ty in range(int((Y0-r)//T),int((Y0+r)//T)+1):
      d=get(Z,tx,ty)
      if not d:continue
      for l in mvt.decode(d).values():
        E=l['extent'];s=T/E;clip=box(-1,-1,E+1,E+1)
        for k,ft in enumerate(l['features']):
          g=shape(ft['geometry']).buffer(0).intersection(clip);h=hkey(ft['properties'])
          if g.is_empty or not h:continue
          i=ft.get('id') or (tx,ty,k);H[i]=h
          for p in getattr(g,'geoms',[g]):
            if p.geom_type=='Polygon':
              cv=lambda q:[((tx*T+x*s-X0)*K,(Y0-((ty+1)*T-y*s))*K) for x,y in q.coords];parts[i].append(Polygon(cv(p.exterior),[cv(q) for q in p.interiors]))
  # 接している屋根のうち高さが近いものは1枚にまとめる
  F=[];hs=[]
  for i,ps in parts.items():
    u=unary_union(ps)
    for p in getattr(u,'geoms',[u]):
      if p.geom_type=='Polygon' and p.area>1:F.append(p);hs.append(H[i])
  par=list(range(len(F)))
  def f(a):
    while par[a]!=a:par[a]=par[par[a]];a=par[a]
    return a
  if not F:raise ValueError('この範囲に建物がありません')
  B=[p.buffer(.15) for p in F];tr=STRtree(B)
  for a,b in zip(*tr.query(B,predicate='intersects')):
    if a<b and int(hs[a]//BIN)==int(hs[b]//BIN) and B[a].intersection(B[b]).length>4:par[f(a)]=f(b)
  G=collections.defaultdict(list)
  for a in range(len(F)):G[f(a)].append(a)
  out=[]
  for r0,m in G.items():
    ar=[F[a].area for a in m];u=unary_union([B[a] for a in m]);hh=sum(hs[a]*x for a,x in zip(m,ar))/sum(ar)
    for p in getattr(u,'geoms',[u]):
      if p.area>=c['amin'] and hh>2.2:out.append((p,hh,r0))
  return out

def pm_get(url):
  """PMTiles を必要な部分だけ読む（手元のファイルでもURLでも）"""
  from pmtiles.reader import Reader,MmapSource
  import gzip,urllib.request
  if url.startswith('http'):
    def src(o,l):
      for i in range(4):
        try:return urllib.request.urlopen(urllib.request.Request(url,headers={'Range':f'bytes={o}-{o+l-1}','User-Agent':'signal-room/1.0'}),timeout=60).read()
        except Exception as e:  # noqa: BLE001
          if i==3:raise
          import time;time.sleep(2*(i+1))
  else:src=MmapSource(open(url,'rb'))
  R=Reader(src);h=R.header()
  def g(z,x,y):
    d=R.get(z,x,y);return gzip.decompress(d) if d and d[:2]==b'\x1f\x8b' else d
  return g,h['max_zoom']

def build(c):
  c=dict(c);c.setdefault('r',1300);c.setdefault('amin',45);k=c['src']
  if k=='glb':B=from_glb(c)
  elif k=='mvt':
    def get(z,x,y):
      f=f"{SRC}/plateau-lod2-mvt/{z}/{x}/{y}.pbf";return open(f,'rb').read() if os.path.exists(f) else None
    B=from_tiles(c,get,16,lambda p:p.get('z'))
  else:
    get,z=pm_get(os.environ.get('CITY_PMTILES') or c['url'])
    def hk(p):
      for n,v in p.items():
        if n.lower().replace('_','').endswith(('measuredheight','height')) and isinstance(v,(int,float)) and v>0:return v
    B=from_tiles(c,get,z,hk)
  O=Point(0,0);B=[b for b in B if b[0].centroid.distance(O)<c['r']]
  if len(B)<100:raise ValueError(f'建物が{len(B)}件しかありません')
  tree=STRtree([b[0] for b in B]);marks=[]
  for m in c.get('marks',[]):
    a,b=merc(m['lat'],m['lon']);X0,Y0=merc(c['lat'],c['lon']);K=math.cos(math.radians(c['lat']));q=Point((a-X0)*K,(Y0-b)*K)
    near=[(B[i][1],i) for i in tree.query(q.buffer(m.get('near',25))) if B[i][0].distance(q)<m.get('near',25)]
    if near:h,i=max(near);p=B[i][0];marks.append(dict(ja=m['ja'],h=round(h,1),x=round(p.centroid.x,1),y=round(p.centroid.y,1),a=round(p.area),i=i))
  own={};head=[];pts=[];n=0
  for n_,m in enumerate(marks):   # 同じ建物の箱はまとめて光らせる
    q=Point(m['x'],m['y'])
    for i in tree.query(q.buffer(60)):
      if i==m['i'] or B[i][2]==B[m['i']][2] or (B[i][0].distance(B[m['i']][0])<2 and B[i][1]>.5*m['h'] and B[i][0].centroid.distance(q)<38):own.setdefault(int(i),n_+1)
  for i,(p,h,_) in enumerate(B):
    p=orient(p.simplify(.7))
    if p.is_empty or p.geom_type!='Polygon':continue
    rs=[p.exterior]+[q for q in p.interiors if Polygon(q).area>40];rs=[[(round(x*10),round(y*10)) for x,y in list(r.coords)[:-1]] for r in rs]
    head+=[round(h*10),own.get(i,0),len(rs)]+[len(r) for r in rs];n+=1
    for r in rs:
      for q in r:pts+=q
  b64=lambda a:base64.b64encode(np.array(a,'<i2').tobytes()).decode()
  for m in marks:m.pop('i')
  meta=dict(id=c['id'],lat=c['lat'],lon=c['lon'],r=c['r'],boxes=n,max=round(max(b[1] for b in B),1))
  o=os.path.join(DIR,'data',c['id']+'.json');json.dump(dict(meta=meta,marks=marks,head=b64(head),pts=b64(pts)),open(o,'w'),ensure_ascii=False,separators=(',',':'))
  import gzip;print(meta,'点',len(pts)//2,'KB(gz)',len(gzip.compress(open(o,'rb').read()))//1024);print('   ',[(m['ja'],m['h'],m['a']) for m in marks])
if __name__=='__main__':
  f=os.path.join(DIR,'cities.json');J=json.load(open(f,encoding='utf-8'));bad=0
  for c in J['cities']:
    if not(c['id'] in sys.argv[1:] or (sys.argv[1:]==['all'] and c.get('src'))):continue
    d=dict(c)
    if not d.get('src'):d.update(src='pmtiles',url=J['pmtiles'])
    try:build(d);c['data']=True
    except Exception as e:print('失敗',c['ja'],type(e).__name__,e);bad=1   # noqa: BLE001
  json.dump(J,open(f,'w',encoding='utf-8'),ensure_ascii=False,indent=1);sys.exit(bad)
