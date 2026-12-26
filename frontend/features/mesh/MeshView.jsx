import React,{useLayoutEffect,useMemo,useRef,useState} from 'react'
import {createPortal} from 'react-dom'
import {createRoot} from 'react-dom/client'
import {$,num,toast} from '../../ui/components.js'
import {Icon} from '../../ui/Workspace.jsx'
import {renderer} from '../viewer/renderer.js'
import {surface} from './surface.js'
import {original} from './api.js'
import {connectivity} from '../fields/contours.js'
import {FieldPanel,linkFields} from '../fields/FieldPanel.jsx'
import './mesh.css'

const label=([s,n])=>s?s+'.'+n:String(n)
const setLabel=s=>s.instance?s.instance+'.'+s.name:s.name

function MeshView({file,data,files,onJump,slots,publish,stage}){
  const jump=file.meshJump,host=useRef(),engine=useRef(),pin=useRef(),pinPosition=useRef()
  const [point,mark]=useState(null)
  const [mode,select]=useState(()=>jump?data.sets.findIndex(s=>!s.instance&&s.name===jump.name):-1)
  const [query,search]=useState(''),[limit,more]=useState(60),[picked,pick]=useState(null)
  const [text,edit]=useState(''),[solo,isolate]=useState(null),[message,say]=useState('')
  const group=data.sets[mode],member=picked==null?null:data.cells[picked]
  const sets=useMemo(()=>data.sets.map((s,i)=>[s,i]).filter(([s])=>setLabel(s).toLowerCase().includes(query.trim().toLowerCase())),[data,query])
  const selected=useMemo(()=>group?.indices||Array.from(data.cells.keys()).filter(i=>mode!==-2||data.cells[i][3]==='line'),[data,mode])
  const visible=useMemo(()=>solo==null?selected:[solo],[selected,solo])
  const items=useMemo(()=>visible.length<=250000?surface(data,visible):[],[data,visible])
  const parents=useMemo(()=>member?data.sets.filter(s=>s.indices.includes(picked)):[],[picked,data])
  const current=jump&&group&&!group.instance&&group.name===jump.name
  const counts=useMemo(()=>{
    const map=new Map()
    for(const i of visible){
      const t=data.cells[i][2]
      map.set(t,(map.get(t)||0)+1)
    }
    return [...map]
  },[visible,data])
  function choose(i){
    select(i);isolate(null);pick(null);mark(null);edit('');say('')
  }
  useLayoutEffect(()=>{
    if(file.fieldRun&&innerWidth>760)$('#layout').classList.remove('no-right')
    if(!items.length)return
    // 选择新集合时清理上一组 GPU 缓冲、相机监听器及拾取索引。
    const abort=new AbortController(),canvas=document.createElement('canvas')
    canvas.setAttribute('aria-label','Finite element mesh')
    host.current.replaceChildren(canvas)
    const view=renderer(canvas,items,hit=>{
      const i=hit?.picked
      if(i!=null&&innerWidth>760)$('#layout').classList.remove('no-right')
      mark(null);pick(i??null);edit(i==null?'':label(data.cells[i]));say('')
    },camera=>{
      if(pin.current&&pinPosition.current){
        const [x,y]=camera.project(pinPosition.current)
        pin.current.style.transform='translate('+x+'px,'+y+'px)'
        pin.current.style.visibility='visible'
      }
    },abort.signal)
    engine.current=view
    view.fit()
    return ()=>{abort.abort();engine.current=null;canvas.remove()}
  },[items])
  useLayoutEffect(()=>{
    if(!member||!items.length)return
    // 标注几何中心或所选节点，绝不把单元中心解释为积分点坐标。
    const ids=point==null?connectivity(member):[point]
    pinPosition.current=[2,3,4].map(k=>ids.reduce((total,id)=>total+data.nodes[id][k],0)/ids.length)
    engine.current?.refresh()
  },[member,point,items])
  function find(e){
    e.preventDefault()
    const value=text.trim().toLowerCase()
    const found=selected.filter(i=>label(data.cells[i]).toLowerCase()===value||String(data.cells[i][1])===value)
    if(found.length!==1){say(found.length?'Enter Instance.label to select one element.':'No such element in the current selection.');return}
    say('');mark(null);pick(found[0]);isolate(found[0])
  }
  function counterpart(){
    const peer=jump.peer,other=files().find(f=>f.id===peer.fileId)
    if(other?.kind!=='model')return toast('The linked IFC has no available preview.',true)
    onJump({...other,linkJump:{guid:peer.guid,peer:{fileId:file.id,set:group.name,name:group.name}}})
  }
  return <>
    {createPortal(<div className="fm-tools">
      <div className="fm-heading">Element sets <span>{num(data.sets.length)}</span></div>
      <input type="search" id="fm-search" aria-label="Find element sets" placeholder="Find an ELSET" value={query} onChange={e=>{search(e.target.value);more(60)}}/>
      <div className="fm-presets">{['All elements','Lines'].map((s,k)=>
        <button key={s} aria-pressed={mode===-1-k} onClick={()=>choose(-1-k)}>{s}</button>)}</div>
      {sets.slice(0,limit).map(([s,i])=><button className="fm-set" key={i} aria-pressed={mode===i}
        title={setLabel(s)} onClick={()=>choose(i)}><Icon name="Layers" size={15}/><span>{setLabel(s)}</span><small>{num(s.indices.length)}</small></button>)}
      {!sets.length&&<p className="help">{data.sets.length?'No matching sets.':'No sets yet. Use Semantic Linking to create them.'}</p>}
      {sets.length>limit&&<button className="outline full" onClick={()=>more(limit+60)}>Show more</button>}
    </div>,slots.tools)}
    {createPortal(<><div className="sectTitle">Mesh inspector</div><div id="details">
      <FieldPanel {...{file,data,items,visible,engine,picked,stage,publish,onJump}}
        scope={solo!=null?'Element '+label(data.cells[solo]):group?setLabel(group):mode===-2?'Lines':'All elements'}
        jump={group&&!group.instance?{...(current?jump:{}),name:group.name}:undefined}
        goTo={(i,n)=>{mark(n);pick(i);edit(label(data.cells[i]));say('')}}/>
      <div className="block fm-meta">
        <div className="miniTitle">{group?'ELSET':'Mesh scope'}</div>
        <b id="fm-selected">{group?setLabel(group):mode===-2?'Line elements':'All elements'}</b>
        <span>{num(selected.length)} elements</span>
        {counts.map(([t,n])=><div key={t} className="fm-type"><span>{t}</span><span>{num(n)}</span></div>)}
        {solo!=null&&<button className="outline full" onClick={()=>isolate(null)}>Show selection</button>}
        {current&&jump.peer&&<button className="outline full" id="fm-peer" onClick={counterpart}><Icon name="Link2" size={16}/>View counterpart</button>}
        {jump?.back&&<button className="outline full" id="fm-back" onClick={()=>files().some(f=>f.id===jump.back.id)?onJump(jump.back):toast('Graph unavailable.',true)}>Back to graph</button>}
      </div>
      <div className="block fm-meta">
        <div className="miniTitle">Inspect an element</div>
        <form onSubmit={find}><input aria-label="Element label" placeholder="Label or Instance.label" value={text} onChange={e=>edit(e.target.value)}/>
          <button className="outline" title="Find element" aria-label="Find element"><Icon name="Search" size={16}/></button></form>
        {message&&<p className="help">{message}</p>}
        {member?<><b>{label(member)} · {member[2]}</b>
          <p className="help">Nodes · {member.slice(4).map(i=>data.nodes[i][1]).join(', ')}</p>
          {parents.map((s,i)=><button className="fm-parent" key={i} onClick={()=>choose(data.sets.indexOf(s))}>{setLabel(s)}</button>)}
          {solo==null&&<button className="outline full" onClick={()=>isolate(picked)}>Isolate element</button>}
        </>:<p className="help">Click an element or enter its label to inspect connectivity and set membership.</p>}
      </div>
      <div className="block fm-meta"><div className="miniTitle">Source INP</div>
        <span>{num(data.nodes.length)} nodes · {num(data.cells.length)} elements</span>
        <span>{num(data.instances.length)} instances</span>
        {data.unsupported.length>0&&<p className="help">No preview for {data.unsupported.join(', ')}</p>}
        <p className="help">Corner faces and member lines. Lines are drawn over solids. Higher-order nodes remain in the INP.</p>
        <a className="outline full" href={original(file.id)} download>Download INP</a>
      </div></div></>,slots.panel)}
    {createPortal(<div className="fm-bar">
      <select aria-label="Mesh view" value="" onChange={e=>engine.current?.view(e.target.value)}>
        <option value="" disabled>View</option>{['Iso','Front','Top','Right'].map(v=><option key={v}>{v}</option>)}</select>
      <button className="icon" aria-label="Fit mesh" title="Fit mesh" onClick={()=>engine.current?.fit()}><Icon name="Maximize"/></button>
      <button className="icon" id="fm-fields" onClick={linkFields} title="Link result fields" aria-label="Link result fields"><Icon name="SlidersHorizontal" size={17}/></button>
      <button className="outline" id="fm-link" onClick={()=>$('#linking').click()}><Icon name="Link2" size={16}/>IFC to INP</button>
    </div>,slots.barTools)}
    {createPortal(<span>{num(visible.length)} elements in view · {num(data.sets.length)} sets</span>,slots.status)}
    {createPortal(<span>Drag to orbit · Right-drag to pan · Scroll to zoom</span>,slots.hints)}
    {member&&items.length>0&&<div ref={pin} className="ff-pin"><span>{point==null?'Element '+label(member):'Node '+label(data.nodes[point])}</span></div>}
    {items.length?<div className="scene" ref={host}/>:<div className="loading">{visible.length>250000?'Select a set with up to 250,000 elements for preview.':'No visible geometry in this selection.'}</div>}
  </>
}
export function mountMesh(ctx){
  const slots={}
  for(const id of ['tools','panel','status','hints','barTools']){
    const slot=document.createElement('div')
    slot.style.display='contents'
    $('#'+id).append(slot);slots[id]=slot
  }
  $('#tag').textContent='INP'
  const box=document.createElement('div')
  // 舞台在 React 子树退出前就会被清空，图例需要独立的挂载点。
  const overlay=document.createElement('div')
  ctx.stage.append(box,overlay)
  const root=createRoot(box)
  root.render(<MeshView {...ctx} stage={overlay} slots={slots}/>)
  const dispose=()=>queueMicrotask(()=>root.unmount())
  dispose.onFileRemoved=id=>{
    if(id!==ctx.file.id)ctx.onJump({...ctx.file,fieldRun:null})
  }
  return dispose
}
