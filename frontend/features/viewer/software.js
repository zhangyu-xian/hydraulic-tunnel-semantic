import {color as fieldColor} from '../fields/contours.js'
// 兼容渲染器。按像素保留深度与对象 ID，避免长三角面遮挡顺序错误。
// 此处的坐标变换与 WebGL 使用相同的 Camera，可单独替换测试。
import {dot} from './camera.js'
const rgb=hex=>hex.slice(1).match(/../g).map(s=>parseInt(s,16))
export function software(canvas,cam){
  const ctx=canvas.getContext('2d')
  const screen=document.createElement('canvas'),surface=screen.getContext('2d')
  let ids,w,h,lookup=[],fieldMap
  function draw(visible,selected){
    const scale=Math.min(2,Math.sqrt(2000000/(cam.w*cam.h)))
    w=Math.ceil(cam.w*scale);h=Math.ceil(cam.h*scale)
    if(screen.width!==w||screen.height!==h){screen.width=w;screen.height=h}
    const image=surface.createImageData(w,h)
    const rgba=image.data
    ids=new Uint32Array(w*h)
    const depth=new Float32Array(w*h).fill(-Infinity)
    const [u,v,n]=cam.axes(),center=cam.center
    const factor=scale/cam.pixel
    let color,key
    let samples,base
    function pixel(off,z,brightness,a=0,b=0){
      if(z<depth[off])return
      depth[off]=z;ids[off]=key
      const i=off*4
      if(samples){
        const t=samples[base]+a*(samples[base+1]-samples[base])+(b?b*(samples[base+2]-samples[base]):0)
        const c=fieldColor(t)
        rgba[i]=c[0];rgba[i+1]=c[1];rgba[i+2]=c[2];rgba[i+3]=255
        return
      }
      rgba[i]=color[0]*brightness+7
      rgba[i+1]=color[1]*brightness+10
      rgba[i+2]=color[2]*brightness+13
      rgba[i+3]=255
    }
    const X=new Float64Array(3),Y=X.slice(),Z=X.slice()
    function triangle(){
      const x=X[0],y=Y[0],z=Z[0]
      const a=X[1]-x,b=Y[1]-y,c=Z[1]-z,d=X[2]-x,e=Y[2]-y,f=Z[2]-z
      const det=a*e-b*d
      if(Math.abs(det)<.00001)return
      const start=Math.max(0,Math.ceil(Math.min(...X))),stop=Math.min(w-1,Math.max(...X))
      const low=Math.max(0,Math.ceil(Math.min(...Y))),high=Math.min(h-1,Math.max(...Y))
      if(stop<start||low>high)return
      const nx=(b*f-c*e)/det,ny=(c*d-a*f)/det
      const inv=1/Math.hypot(nx,ny,1)
      const normal=n.map((m,i)=>(m+nx*u[i]-ny*v[i])*inv)
      const light=.57+.27*Math.max(0,dot(normal,[.46,-.49,.74]))+.19*inv+.1*normal[2]
      for(let j=low;j<=high;j++){
        let l=((start-x)*e-(j-y)*d)/det
        let r=((j-y)*a-(start-x)*b)/det
        for(let i=start;i<=stop;i++,l+=e/det,r-=b/det){
          if(l>=-1e-7&&r>=-1e-7&&l+r<=1.0000001)pixel(j*w+i,z+l*c+r*f,light,l,r)
        }
      }
    }
    function line(radius,point){
      const x=X[0],y=Y[0],z=Z[0]
      const a=point?0:X[1]-x,b=point?0:Y[1]-y,c=point?0:Z[1]-z
      const den=a*a+b*b||1
      const start=Math.max(0,Math.floor(Math.min(x,x+a)-radius)),stop=Math.min(w-1,Math.max(x,x+a)+radius)
      const low=Math.max(0,Math.floor(Math.min(y,y+b)-radius)),high=Math.min(h-1,Math.max(y,y+b)+radius)
      for(let j=low;j<=high;j++)for(let i=start;i<=stop;i++){
        const t=Math.max(0,Math.min(1,((i-x)*a+(j-y)*b)/den))
        if((i-x-t*a)**2+(j-y-t*b)**2<=radius*radius)pixel(j*w+i,z+t*c,.96,t)
      }
    }
    const picks=[]
    for(const kind of ['mesh','lines','points']){
      const count=kind==='mesh'?3:kind==='lines'?2:1
      if(count<3)depth.fill(-Infinity)
      for(const item of visible){
        const range=item[kind]
        if(!range)continue
        const p=item.coords,stop=3*(range[0]+range[1])
        samples=fieldMap?.get(item)
        color=rgb(selected===item?'#e5198d':item.color)
        key=picks.push(item)
        for(let i=range[0]*3;i<stop;i+=3*count){
          base=i/3-range[0]
          if(item.indices)key=picks.push([item,item.indices[(i/3-range[0])/count]])
          for(let k=0;k<count;k++){
            const j=i+k*3,x=p[j]-center[0],y=p[j+1]-center[1],z=p[j+2]-center[2]
            X[k]=w/2+(x*u[0]+y*u[1]+z*u[2])*factor
            Y[k]=h/2-(x*v[0]+y*v[1]+z*v[2])*factor
            Z[k]=(x*n[0]+y*n[1]+z*n[2])*factor
          }
          if(count===3)triangle()
          else line(scale*((count===1?5:samples?2.25:1.1)+(item===selected?1.7:0)),count===1)
        }
      }
    }
    lookup=picks
    surface.putImageData(image,0,0)
    ctx.clearRect(0,0,canvas.width,canvas.height)
    ctx.imageSmoothingQuality='high'
    ctx.drawImage(screen,0,0,canvas.width,canvas.height)
  }
  function pick(x,y,visible){
    const i=Math.floor(x*w/cam.w),j=Math.floor(y*h/cam.h)
    if(!ids)return null
    for(let k=0;k<6;k++){
      for(let u=i-k;u<=i+k;u++)for(let v=j-k;v<=j+k;v++){
        if(u<0||u>=w||v<0||v>=h)continue
        const index=ids[u+v*w]
        if(index){
          const value=lookup[index-1]
          if(Array.isArray(value))return {...value[0],picked:value[1]}
          return visible.includes(value)?value:null
        }
      }
    }
    return null
  }
  return {draw,pick,paint(map){fieldMap=map},dispose(){ids=null},fallback:true}
}
