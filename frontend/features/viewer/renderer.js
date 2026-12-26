import {software} from './software.js'
import {Camera} from './camera.js'

import {threeRenderer} from './threeRenderer.js'

export function renderer(canvas,items,onSelect,onFrame,signal){
  const camera=new Camera(items)
  let backend
  try{
    backend=threeRenderer(canvas,camera,items)
  }catch(error){
    console.warn('WebGL initialization failed. Switching to software rendering.',error)
    const fresh=canvas.cloneNode()
    canvas.replaceWith(fresh)
    canvas=fresh
  }
  if(!backend)backend=software(canvas,camera)
  let visible=items,selected=null,tool='orbit',drag=null,raf=0
  function render(){
    if(raf)return
    raf=requestAnimationFrame(()=>{
      raf=0
      backend.draw(visible,selected)
      onFrame(camera,backend.fallback)
    })
  }
  function resize(){
    const w=canvas.clientWidth||1,h=canvas.clientHeight||1
    const scale=Math.min(devicePixelRatio||1,2)
    canvas.width=Math.round(w*scale);canvas.height=Math.round(h*scale)
    camera.resize(w,h);render()
  }
  const resizeObserver=new ResizeObserver(resize)
  resizeObserver.observe(canvas)
  resize()
  canvas.oncontextmenu=e=>e.preventDefault()
  canvas.onpointerdown=e=>{
    canvas.setPointerCapture(e.pointerId)
    drag={x:e.clientX,y:e.clientY,pan:e.button!==0||tool==='pan'||e.shiftKey,moved:false}
  }
  canvas.onpointermove=e=>{
    if(!drag)return
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y
    if(!drag.moved&&Math.hypot(dx,dy)<3)return
    if(drag.pan)camera.pan(dx,dy)
    else camera.rotate(dx,dy)
    Object.assign(drag,{x:e.clientX,y:e.clientY,moved:true})
    render()
  }
  canvas.onpointerup=e=>{
    if(drag&&!drag.moved&&e.button===0)onSelect(backend.pick(e.offsetX,e.offsetY,visible,selected))
    drag=null
  }
  canvas.onpointercancel=()=>drag=null
  canvas.onwheel=e=>{
    e.preventDefault()
    camera.zoom(Math.exp(Math.max(-.7,Math.min(.7,e.deltaY*.0014))),e.offsetX,e.offsetY)
    render()
  }
  signal.addEventListener('abort',()=>{
    resizeObserver.disconnect();cancelAnimationFrame(raf);backend.dispose()
  },{once:true})
  return {
    update(v,s){visible=v;selected=s;render()},
    paint(map){backend.paint?.(map);render()},
    refresh:render,
    tool(t){tool=t;canvas.style.cursor=t==='pan'?'grab':'default'},
    fit(it=visible){camera.fit(it);render()},
    zoom(r){camera.zoom(r);render()},
    view(v){camera.view(v);camera.fit(visible);render()}
  }
}
