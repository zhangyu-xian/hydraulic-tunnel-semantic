import {$,btn,esc,icon,inspector,modal,rows,num,toast} from '../../ui/components.js'
import {renderer} from './renderer.js'
import {bounds} from './camera.js'

const colors={'Lining':'#9cb5c9','Shotcrete':'#8099af','Steel ribs':'#087a80','Rock bolts':'#cb7234',
  'Alignment':'#ff8e27','Stations':'#bc4468','Walkway':'#62778b','Geology':'#c5af99','Excavation':'#c99655'}
const pretty=s=>s.replace('IFC4X3','IFC 4.3').replace('IFC4X4','IFC 4.4').split('_')[0]
function decorate(file,data,overlay=false){
  return data.items.filter(i=>!overlay||i.lines||i.points).map(i=>{
    // 叠加只取点和线，保留各自文件的 ID。严禁以 Name 或相同 STEP 编号合并对象。
    const e={...i,source:file,coords:i.positions ?? data.positions}
    if(overlay)delete e.mesh
    e.color=colors[e.layer]||'#84a7bd'
    return e
  })
}
function guide(cam,grid,show,visible){
  const w=cam.w,h=cam.h,dpr=Math.min(devicePixelRatio||1,2)
  grid.width=Math.round(w*dpr);grid.height=Math.round(h*dpr)
  const ctx=grid.getContext('2d')
  ctx.scale(dpr,dpr)
  const [x,y,z]=cam.axes()
  if(show&&visible.length&&Math.abs(z[2])>.035){
    const bottom=bounds(visible)[0][2],p=cam.project([cam.center[0],cam.center[1],bottom])
    const step=10**Math.floor(Math.log10(cam.pixel*68))
    const unit=[1,2,5,10].find(n=>n*step/cam.pixel>=35)*step
    ctx.save();ctx.translate(...p)
    ctx.transform(x[0],-y[0],x[1],-y[1],0,0)
    const gap=unit/cam.pixel,n=Math.min(550,Math.ceil((Math.hypot(w,h)+Math.abs(p[1]))/Math.abs(z[2])/gap))
    for(let i=0;i<2;i++){
      ctx.beginPath()
      for(let k=-n;k<=n;k++){
        const pos=k*gap-(cam.center[i]%unit)/cam.pixel
        if(i===0){ctx.moveTo(pos,-n*gap);ctx.lineTo(pos,n*gap)}
        else {ctx.moveTo(-n*gap,pos);ctx.lineTo(n*gap,pos)}
      }
      ctx.lineWidth=.9/Math.abs(z[2]);ctx.strokeStyle='#94a8ba3a';ctx.stroke()
    }
    ctx.restore()
  }
  const s=10**Math.floor(Math.log10(cam.pixel*97)),m=([1,2,5,10].filter(k=>k*s<100*cam.pixel).pop()||1)*s
  $('#scale').style.width=m/cam.pixel+'px'
  $('#scale').textContent=m<1?Number((m*1000).toPrecision(3))+' mm':Number(m.toPrecision(3))+' m'
  ctx.translate(w-58,58);ctx.lineWidth=1.6
  for(const k of [0,1,2].sort((a,b)=>z[a]-z[b])){
    const u=x[k]*29,v=-y[k]*29
    ctx.fillStyle=ctx.strokeStyle=['#ce5956','#2f987b','#437cca'][k]
    ctx.beginPath();ctx.moveTo(0,0);ctx.lineTo(u,v);ctx.stroke()
    ctx.beginPath();ctx.arc(u,v,3.4,0,Math.PI*2);ctx.fill()
    ctx.font='600 11px system-ui';ctx.textAlign='center';ctx.textBaseline='middle'
    ctx.fillText('XYZ'[k],u*1.42,v*1.42)
  }
}
const searchBox='<label class="search">'+icon('Search',15)+'<input type="search" placeholder="Find name, ID or type" aria-label="Find elements"></label>'
export function viewer({stage,file,data,files,signal,load,onJump}){
  let engine,controller,items=[],visible=[],selected=null,overlay=null,grid=true,isolated=false
  const hidden=new Set(['Geology','Excavation'])
  const expanded=new Set()
  let term=''
  $('#tag').textContent=pretty(data.schema)
  $('#barTools').innerHTML=btn('grid','Grid2X2','Toggle grid','on')+btn('wide','Maximize','Expand viewer')
  $('#tools').innerHTML='<div class="sectTitle"><strong>Model layers</strong>'+btn('reveal','Eye','Show all layers')+'</div><div class="tree">'+searchBox+'<div id="layers"></div></div>'
  stage.innerHTML='<div class="scene"><canvas id="ground"></canvas><canvas id="model" aria-label="Interactive 3D model"></canvas></div>'+
    '<select id="direction" aria-label="View direction"><option value="Iso">Isometric</option><option>Front</option><option>Right</option><option>Top</option><option disabled>Custom</option></select>'+
    '<div id="scale"></div><div id="overlayLabel"></div><div id="floating">'+
    btn('orbit','Orbit','Orbit · drag','on')+btn('pan','Hand','Pan · drag')+'<span class="divider"></span>'+
    btn('in','ZoomIn','Zoom in')+btn('out','ZoomOut','Zoom out')+btn('fit','Scan','Fit visible (F)')+
    '<span class="divider"></span>'+btn('isolate','Focus','Isolate selected')+btn('reset','RotateCcw','Reset view')+'</div>'
  const action=id=>$('[data-action="'+id+'"]')
  $('#hints').innerHTML='<span>Drag to orbit</span><span>Right-drag to pan</span><span>Scroll to zoom</span>'
  function reload(){
    controller?.abort()
    controller=new AbortController()
    items=decorate(file,data).concat(overlay?.items||[])
    items.forEach((e,i)=>e.index=i)
    if(items.every(i=>hidden.has(i.layer)))hidden.clear()
    $('#model').replaceWith($('#model').cloneNode())
    const canvas=$('#model')
    engine=renderer(canvas,items,el=>select(el), (cam,fallback)=>{
      guide(cam,$('#ground'),grid,visible)
      const standard=Math.abs(cam.az-46*Math.PI/180)<1e-5&&Math.abs(cam.el-22*Math.PI/180)<1e-5
      if(!standard&&$('#direction').value==='Iso')$('#direction').value='Custom'
      if(fallback)$('#hints').textContent='Software rendering · Drag to orbit · Scroll to zoom'
    },controller.signal)
    $('#model').addEventListener('pointermove',e=>{if(e.buttons===1&&!action('pan').classList.contains('on'))$('#direction').value='Custom'})
    selected=null;isolated=false
    $('#direction').value='Iso'
    action('orbit').click()
    $('#overlayLabel').innerHTML=overlay?'<button title="Remove linework">'+icon('Layers',14)+esc(overlay.name)+icon('X',14)+'</button>':''
    update();engine.fit()
  }
  function tree(){
    const groups=new Map()
    for(const e of items){
      if(!groups.has(e.layer))groups.set(e.layer,[])
      groups.get(e.layer).push(e)
    }
    const layers=[...groups.entries()].sort(([a],[b])=>Number(hidden.has(a))-Number(hidden.has(b))||a.localeCompare(b))
    let html=''
    for(const [layer,group] of layers){
      const filtered=term?group.filter(i=>[i.name,i.entity,i.objectType,i.guid,'#'+i.id,i.layer].join(' ').toLowerCase().includes(term)):group
      if(!filtered.length)continue
      const open=term||expanded.has(layer)
      html+='<div class="group '+(hidden.has(layer)?'muted':'')+'"><button data-layer="'+esc(layer)+'">'+icon(open?'ChevronDown':'ChevronRight',14)+'<i style="background:'+group[0].color+'"></i><span class="clip">'+esc(layer)+'</span><small>'+filtered.length+'</small></button><button class="icon" data-hide="'+esc(layer)+'" title="Toggle '+esc(layer)+'">'+icon(hidden.has(layer)?'EyeOff':'Eye',16)+'</button></div>'
      if(open) for(const e of filtered.sort((a,b)=>a.name.localeCompare(b.name,'en',{numeric:true}))){
        html+='<button class="element '+(e===selected?'picked':'')+'" data-item="'+e.index+'"><span class="clip">'+esc(e.name)+'</span><small>#'+e.id+'</small></button>'
      }
    }
    $('#layers').innerHTML=html||'<p class="help">No matching elements.</p>'
  }
  function details(){
    let html=''
    if(selected){
      const e=selected
      html='<div class="block"><div class="miniTitle">Selected element<span class="stretch"></span>'+btn('clear','X','Clear selection')+'</div><div class="headline">'+esc(e.name)+'</div><div class="subline">'+esc(e.entity)+'</div>'+
        '<div class="actions elActions"><button class="outline" id="focusElement">'+icon('Scan',15)+'Focus</button><button class="outline" id="solo">'+icon('Focus',15)+(isolated?'Restore':'Isolate')+'</button></div></div>'+
        '<div class="block"><div class="miniTitle">Identity</div>'+rows([['STEP ID','#'+e.id],...(e.ifcName!==undefined?[['IFC name',e.ifcName||'—']]:[]),['Object type',e.objectType||'—'],['Layer',e.layer],['Source',e.source.name]])+
        '<div class="gid">GlobalId '+btn('copy','Copy','Copy GlobalId')+'</div><code>'+esc(e.guid||'—')+'</code></div>'+
        '<div class="block"><div class="miniTitle">Geometry · m</div>'+rows([['Shape',[e.mesh?'Surface':null,e.lines?'Line':null,e.points?'Point':null].filter(Boolean).join(' + ')],...['X','Y','Z'].map((k,i)=>[k+' range',e.box.map(p=>Number(p[i].toFixed(4))).join(' … ')])])+'</div>'
    }else{
      const stats=[['Box','Solids','mesh'],['Waypoints','Lines','lines'],['MapPin','Points','points']]
      html='<div class="block"><div class="miniTitle">Model overview</div><div class="big">'+num(items.length)+'<span>elements</span></div>'+
       '<div class="stats">'+stats.map(([ic,t,prop])=>'<div>'+icon(ic,16)+'<b>'+num(items.filter(i=>i[prop]).length)+'</b><small>'+t+'</small></div>').join('')+'</div></div>'+
       '<div class="block"><div class="miniTitle">File details</div>'+rows([['Schema',data.schema],['Length unit',data.unit],['Layers',new Set(items.map(x=>x.layer)).size],['Triangles',num(data.triangles)],['Skipped',data.skipped]])+'</div>'
    }
    if(file.graphJump){
      html+='<div class="block"><button class="outline full" id="rd-back">'+icon('Waypoints',16)+'Back to graph</button></div>'
    }
    const jump=file.linkJump
    if(jump && selected?.source.id===file.id && selected.guid===jump.guid){
      html+='<div class="block"><div class="miniTitle">Semantic link</div><button class="outline full" id="lk-peer">'+icon('Link2',16)+'View counterpart</button><p class="help">'+esc(jump.peer.name||jump.peer.guid)+'</p></div>'
    }
    html+='<div class="block"><div class="miniTitle">Linework</div><button class="outline full" id="chooseOverlay">'+icon(overlay?'X':'Layers2',16)+(overlay?'Remove linework':'Overlay from IFC')+'</button><p class="help">Show lines and points from another IFC in the same coordinate frame.</p></div>'
    if(!selected)html+='<div class="block tips">'+icon('MousePointerClick',20)+'<p class="help">Select an element in the model or layer list to inspect its properties.</p></div>'
    inspector(selected?'Properties':'Inspector',html)
    if(selected){
      action('clear').onclick=()=>select(null)
      $('#focusElement').onclick=()=>engine.fit([selected])
      $('#solo').onclick=isolate
      action('copy').onclick=async()=>{try{await navigator.clipboard.writeText(selected.guid);toast('GlobalId copied')}catch{toast('Select the GlobalId text to copy.',true)}}
    }
    if(file.graphJump)$('#rd-back').onclick=()=>{
      const back=file.graphJump.back
      if(files().some(f=>f.id===back.id))onJump({...back,graphs:back.graphs.filter(id=>files().some(f=>f.id===id))})
      else toast('The graph is no longer in this workspace.',true)
    }
    const peer=$('#lk-peer')
    if(peer)peer.onclick=()=>{
      const other=files().find(f=>f.id===jump.peer.fileId)
      if(other?.kind==='mesh'&&jump.peer.set)return onJump({...other,meshJump:{name:jump.peer.set,peer:{fileId:file.id,guid:jump.guid,name:selected.name}}})
      if(other?.kind!=='model')return toast('The linked IFC revision has no available preview.',true)
      onJump({...other,linkJump:{guid:jump.peer.guid,peer:{fileId:file.id,guid:jump.guid,name:selected.name}}})
    }
    $('#chooseOverlay').onclick=overlay?clearOverlay:choose
  }
  async function choose(){
    const others=files().filter(f=>f.kind==='model'&&f.id!==file.id)
    const d=modal('Overlay linework','<p>Add only lines and points. No coordinate adjustment or semantic matching is applied. Check source revisions and origins first.</p><div class="choices">'+
      (others.map(f=>'<button class="outline" data-file="'+f.id+'">'+icon('Box',16)+esc(f.name)+'</button>').join('')||'<p>Import another IFC file first.</p>')+'</div>')
    d.querySelectorAll('[data-file]').forEach(b=>b.onclick=async()=>{
      const f=others.find(f=>f.id===b.dataset.file)
      d.close()
      try{
        const extra=await load(f,signal,{lineworkOnly:true})
        if(signal.aborted||!files().includes(f))return
        const add=decorate(f,extra,true)
        if(!add.length) return toast('No previewable lines or points in this file.',true)
        overlay={id:f.id,name:f.name,items:add,warnings:extra.warnings}
        reload()
        toast(num(add.length)+' line and point elements added')
      }catch(e){if(!signal.aborted)toast(e.message,true)}
    })
  }
  function clearOverlay(){overlay=null;reload()}
  $('#overlayLabel').onclick=clearOverlay
  function update(){
    visible=items.filter(i=>!hidden.has(i.layer)&&(!isolated||i===selected))
    engine.update(visible,selected)
    tree();details()
    action('isolate').disabled=!selected
    action('isolate').classList.toggle('on',isolated)
    const notes=[...data.warnings,...(overlay?.warnings||[]).map(w=>overlay.name+' — '+w)]
    $('#status').innerHTML='<i></i>'+num(visible.length)+' of '+num(items.length)+' visible'+
       (notes.length?'<button class="notice">'+icon('TriangleAlert',14)+'Preview notes</button>':'')
    if(notes.length) $('.notice').onclick=()=>modal('Preview notes',notes.map(m=>'<p>'+esc(m)+'</p>').join('<br>'))
  }
  function select(el){
    if(!el||selected!==el)isolated=false
    selected=el
    if(el){
      hidden.delete(el.layer)
      $('#layout').classList.remove('no-right')
      if(innerWidth<=760)$('#layout').classList.add('no-left')
    }
    update()
  }
  function isolate(){
    if(!selected)return
    isolated=!isolated;update();engine.fit()
  }
  $('#layers').onclick=e=>{
    const b=e.target.closest('button')
    if(!b)return
    const {layer,hide,item}=b.dataset
    if(layer){
      if(term){term='';$('.tree input').value='';expanded.delete(layer)}
      else if(expanded.has(layer))expanded.delete(layer)
      else expanded.add(layer)
      tree()
    }
    if(hide){
      isolated=false
      if(hidden.has(hide))hidden.delete(hide)
      else {hidden.add(hide);if(selected?.layer===hide)selected=null}
      update();engine.fit()
    }
    if(item!=null)select(items[Number(item)])
  }
  $('.tree input').oninput=e=>{term=e.target.value.toLowerCase().trim();tree()}
  action('reveal').onclick=()=>{hidden.clear();isolated=false;update();engine.fit()}
  action('grid').onclick=()=>{grid=!grid;action('grid').classList.toggle('on',grid);engine.refresh()}
  action('wide').onclick=()=>{
    const el=$('#layout'),state=!(el.classList.contains('no-left')&&el.classList.contains('no-right'))
    el.classList.toggle('no-left',state);el.classList.toggle('no-right',state)
    action('wide').innerHTML=icon(state?'Minimize':'Maximize')
    setTimeout(()=>{if(!signal.aborted)engine.fit()},60)
  }
  for(const t of ['orbit','pan'])action(t).onclick=()=>{
    engine.tool(t)
    for(const id of ['orbit','pan'])action(id).classList.toggle('on',t===id)
  }
  action('fit').onclick=()=>engine.fit()
  action('in').onclick=()=>engine.zoom(.78)
  action('out').onclick=()=>engine.zoom(1.28)
  action('isolate').onclick=isolate
  action('reset').onclick=()=>{
    hidden.clear();hidden.add('Geology');hidden.add('Excavation')
    if(items.every(i=>hidden.has(i.layer)))hidden.clear()
    select(null);$('#direction').value='Iso';engine.view('Iso')
  }
  $('#direction').onchange=e=>engine.view(e.target.value)
  const onKey=e=>{
    if(e.target.matches('input,select,textarea')||document.querySelector('dialog[open]')||e.ctrlKey||e.metaKey)return
    if(e.key==='Escape'){const was=isolated;select(null);if(was)engine.fit()}
    if(e.key.toLowerCase()==='f')engine.fit()
  }
  window.addEventListener('keydown',onKey)
  reload()
  // 跳转时只在原文件中查找指定 GlobalId。无法预览也不改变已生成的链接。
  const target=file.linkJump||file.graphJump
  if(target){
    const item=items.find(e=>e.guid===target.guid)
    if(item){select(item);engine.fit([item])}
    else toast('This linked object has no supported preview geometry.',true)
  }
  // 切换模块时释放图形缓存并移除旧监听器，删除叠加来源时即时撤销叠加。
  function dispose(){
    controller.abort()
    window.removeEventListener('keydown',onKey)
  }
  dispose.onFileRemoved=id=>{if(overlay?.id===id)clearOverlay()}
  return dispose
}
