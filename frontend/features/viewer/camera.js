// 所有几何在后端统一为米，镜头只改变正交投影，不改变模型坐标。
export const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
export const diff=(a,b)=>a.map((v,i)=>v-b[i])
export function bounds(items){
  const lo=[Infinity,Infinity,Infinity],hi=lo.map(v=>-v)
  for(const item of items) for(let i=0;i<3;i++){
    lo[i]=Math.min(lo[i],item.box[0][i])
    hi[i]=Math.max(hi[i],item.box[1][i])
  }
  return [lo,hi]
}
export const mid=([a,b])=>a.map((v,i)=>(v+b[i])/2)
export class Camera {
  constructor(items){
    const box=bounds(items)
    this.origin=mid(box)
    this.center=this.origin
    this.depth=Math.max(.1,Math.hypot(...diff(...box)))*2
    this.view('Iso')
    this.halfWidth=10
    this.w=800;this.h=500
  }
  resize(w,h){this.w=w;this.h=h}
  view(name){
    const [az,el]={Iso:[46,22],Top:[0,90],Front:[0,0],Right:[90,0]}[name]
    this.az=az*Math.PI/180
    this.el=el*Math.PI/180
  }
  axes(){
    const c=Math.cos(this.az),s=Math.sin(this.az),v=Math.cos(this.el),z=Math.sin(this.el)
    return [[c,s,0],[-s*z,c*z,v],[s*v,-c*v,z]]
  }
  get pixel(){return 2*this.halfWidth/this.w}
  fit(items){
    if(!items.length)return
    const [a,b]=bounds(items)
    this.center=mid([a,b])
    const d=diff(b,a)
    const [x,y]=this.axes()
    const size=t=>d.reduce((s,v,i)=>s+v*Math.abs(t[i]),0)
    this.halfWidth=Math.max(size(x)*.61,size(y)*.7*this.w/this.h,.1)
  }
  pan(x,y){
    const [u,v]=this.axes()
    this.center=this.center.map((n,i)=>n+(y*v[i]-x*u[i])*this.pixel)
  }
  zoom(r,x=this.w/2,y=this.h/2){
    const old=this.halfWidth
    this.halfWidth=Math.max(.0005,Math.min(this.depth*80,old*r))
    this.pan((x-this.w/2)*(1-old/this.halfWidth),(y-this.h/2)*(1-old/this.halfWidth))
  }
  rotate(dx,dy){
    this.az-=dx*.008
    this.el=Math.max(-1.57,Math.min(Math.PI/2,this.el+dy*.008))
  }
  project(p){
    const [u,v]=this.axes(),d=diff(p,this.center)
    return [this.w/2+dot(d,u)/this.pixel,this.h/2-dot(d,v)/this.pixel]
  }
}
