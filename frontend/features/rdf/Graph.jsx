import {report as fieldReport} from '../fields/api.js'
import React,{useEffect,useMemo,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {createPortal} from 'react-dom'
import {Icon} from '../../ui/Workspace.jsx'
import {$,toast,num} from '../../ui/components.js'
import * as api from './api.js'
import {Canvas} from './Canvas.jsx'
import {combine,project,title,caption} from './layout.js'
import './graph.css'

const empty={nodes:[],edges:[],total:0}
function icon(name,tip,fn,disabled=false){
  return <button className="icon" aria-label={tip} title={tip} onClick={fn} disabled={disabled}><Icon name={name}/></button>
}
function Term({label,children}){
  if(!children)return null
  return <div className="rg-term"><small>{label}</small><span>{children}</span></div>
}
function Inspector({item,data,mode,choose,focus,expand,group,files,back,open}){
  const node=item?.key
  const fieldDoc=group.find(d=>d.field_run&&d.part==='ResultFieldMetadata.ttl'&&d.id===item?.file)
  const [fields,setFields]=useState(null)
  useEffect(()=>{
    const ctrl=new AbortController()
    setFields(null)
    if(fieldDoc)fieldReport(fieldDoc.field_run,ctrl.signal).then(x=>{if(!ctrl.signal.aborted)setFields(x)}).catch(()=>{})
    return ()=>ctrl.abort()
  },[fieldDoc?.field_run])
  const fieldId=fields?.graph.fields[node]
  const fieldMesh=fields&&fields.id===fieldDoc?.field_run&&files().find(f=>f.id===fields.mesh)
  const related=node?data.edges.filter(e=>e.source===node||e.target===node):[]
  const owner=group.find(d=>d.id===item?.file)
  const mesh=files().find(f=>f.id===item?.mesh_id&&f.kind==='mesh')
  const model=files().find(f=>f.id===item?.ifc&&f.kind==='model')
  const ttl=item?.sha&&files().find(f=>f.owl?.sha256===item.sha)
  function jump(){
    open({...model,graphJump:{guid:item.guid,back}})
  }
  async function instance(){
    try{
      const hits=await api.search([ttl.id],item.guid)
      const found=hits.filter(n=>n.guid===item.guid&&n.step===item.step)
      if(found.length!==1)throw Error('No unique matching instance in this graph.')
      open(api.openGraph([ttl],{graphFocus:found[0].key,returnTo:back}))
    }catch(e){toast(e.message,true)}
  }
  return <>
    <div className="sectTitle"><strong>{node?'Node details':item?'Edge details':'Graph details'}</strong>
      {icon('PanelRightClose','Hide details',()=>$('#layout').classList.add('no-right'))}</div>
    <div id="details" className="rg-details">
      {item&&<div className="rg-info">
        <small className="rg-type">{node?({source:'From · LinkElement',target:'To · LinkElement',shared:'From and to · LinkElement',literal:'Literal',iri:'IRI',instance:'IFC instance',blank:'Blank node'})[item.kind]:item.raw?'Link projection':'Predicate'}</small>
        <h3 id="rg-selected">{node?title(item):item.label}</h3>
        {node?<><Term label="Type">{item.entity||item.cls}</Term>
          {item.step&&<Term label="STEP instance">{'#'+item.step}</Term>}
          {item.element_set&&<Term label="Elements">{item.element_count.toLocaleString()+' · '+item.element_types.join(', ')}</Term>}
          <Term label="Document">{item.document}</Term>
          <Term label={item.field||'GlobalId'}>{item.guid||item.identifier}</Term>
          <Term label="Datatype">{item.datatype}</Term><Term label="Language">{item.lang}</Term></>:
          <><Term label="From">{title(data.nodes.find(n=>n.key===item.source))}</Term>
            <Term label="To">{title(data.nodes.find(n=>n.key===item.target))}</Term>
            <Term label="Named graph">{item.graph}</Term></>}
        {mode==='raw'&&node&&<div className="rg-options">
          <button className="outline" id="rg-focus" onClick={()=>focus(node)}><Icon name="Focus" size={14}/>Focus</button>
          <button className="outline" id="rg-expand" onClick={()=>expand(node)}><Icon name="Plus" size={14}/>Expand</button>
        </div>}
        {mode==='links'&&<button className="outline rg-wide" id="rg-raw-link" onClick={()=>focus(item.raw)}>Inspect RDF link</button>}
        {fieldMesh&&(fieldId!=null||node===fields.graph.focus)&&<button className="outline rg-wide" id="rg-field"
          onClick={()=>open({...fieldMesh,fieldRun:fields.id,fieldIndex:fieldId??0,meshJump:{back}})}><Icon name="Layers" size={15}/>View contours</button>}
        {mesh&&item.element_set&&<button className="outline rg-wide" id="rg-mesh" onClick={()=>open({...mesh,meshJump:{name:item.element_set,back}})}><Icon name="Layers" size={15}/>Locate in INP</button>}
        {model&&item.guid&&<button className="outline rg-wide" id="rg-model" onClick={jump}><Icon name="Box" size={15}/>Locate in IFC</button>}
        {ttl&&item.guid&&<button className="outline rg-wide" id="rg-instance" onClick={instance}>Open ifcOWL instance</button>}
        <Term label={node?item.kind==='literal'?'Literal value':item.kind==='blank'?'Blank node ID':'IRI':item.raw?'Link IRI':'Predicate IRI'}>{item.value||item.predicate}</Term>
        <Term label="Source file">{owner?.name}</Term>
      </div>}
      {node&&<div className="rg-info"><div className="rg-overline">Visible connections · {related.length}</div>
        {related.map((e,i)=>{
          const other=data.nodes.find(n=>n.key===(e.source===node?e.target:e.source))
          return <div className="rg-connection" key={i}>
            <button onClick={()=>choose(e)} title={e.predicate}>{e.source===node?'→ ':'← '}{e.label}</button>
            <button onClick={()=>choose(other)} title={other.value}>{title(other)}</button>
          </div>
        })}</div>}
      <div className="rg-info">
        <div className="rg-overline">Graph sources · {group.length}</div>
        {group.map(f=><div className="rg-src" key={f.id}><a download href={api.original(f.id)}><Icon name="Download" size={14}/>{f.name}</a>
          <small>{f.syntax} · {num(f.triples)} triples</small>
          {f.owl&&<><small>IFC4X4 · {num(f.owl.instances)} verified STEP instances</small><small>{f.owl.source_name}</small></>}
        </div>)}
      </div>
    </div>
  </>
}

function Explorer({file,files,onJump,slots,signal}){
  const group=useMemo(()=>{
    const ids=file.graphs||[file.id]
    const selected=ids.map(id=>files().find(f=>f.id===id)).filter(Boolean)
    if(!file.graphs&&file.field_run)selected.push(...files().filter(f=>f.id!==file.id&&f.field_run===file.field_run))
    if(!file.graphs&&file.run)selected.push(...files().filter(f=>f.id!==file.id&&f.run===file.run))
    return selected
  },[file])
  const ids=useMemo(()=>group.map(f=>f.id),[group])
  const hasLinks=group.some(f=>f.links)
  const [nav,go]=useState(file.graphNav||{mode:file.graphMode||(hasLinks&&!file.field_run?'links':'raw'),focus:file.graphFocus||(file.part==='ResultFieldMetadata.ttl'?file.field_focus:null),offset:0,direction:'both',predicate:''})
  const [term,search]=useState(file.graphTerm||''),[hits,setHits]=useState([]),[layout,setLayout]=useState('layered')
  const [scene,setScene]=useState(empty),[item,setItem]=useState(null),[error,setError]=useState(''),[busy,working]=useState(false)
  const [history,remember]=useState([]),[filter,setFilter]=useState(nav.predicate)
  const latest=useRef(0),isLinks=nav.mode==='links'
  const mode=nav.mode,limit=isLinks?5:10
  const back={...file,graphs:ids,graphNav:nav,graphTerm:term}
  const lookup=isLinks?term:''
  const total=group.reduce((s,f)=>s+f.triples,0)
  useEffect(()=>{
    const controller=new AbortController()
    const stamp=++latest.current
    setError('');working(true)
    const timer=setTimeout(async()=>{
      try{
        let data
        if(isLinks){
          const res=await api.links(ids,lookup,nav.offset,controller.signal)
          data={...project(res.links),total:res.total,offset:res.offset}
        }else{
          const {mode,...params}=nav
          data=await api.view(ids,{...params,limit},controller.signal)
        }
        if(stamp!==latest.current||controller.signal.aborted)return
        setScene(data);setItem(data.nodes.find(n=>n.key===data.focus)||data.nodes[0]||null)
      }catch(e){
        if(!controller.signal.aborted){setError(e.message);setScene(empty);setItem(null)}
      }finally{if(!controller.signal.aborted&&latest.current===stamp)working(false)}
    },isLinks&&lookup?180:0)
    return ()=>{clearTimeout(timer);controller.abort()}
  },[ids,nav,lookup])
  useEffect(()=>{
    if(isLinks)return
    const ctrl=new AbortController()
    const timer=setTimeout(()=>api.search(ids,term,ctrl.signal).then(rows=>{
      if(!ctrl.signal.aborted)setHits(rows)
    }).catch(e=>{if(!ctrl.signal.aborted)setError(e.message)}),term?200:0)
    return ()=>{clearTimeout(timer);ctrl.abort()}
  },[term,ids,isLinks])
  function choose(n){
    setItem(n)
    if(innerWidth>760)$('#layout').classList.remove('no-right')
    if(slots.panel.querySelector('#details'))slots.panel.querySelector('#details').scrollTop=0
  }
  function focus(key){
    remember(stack=>[...stack.slice(-24),{...nav,term}])
    go({mode:'raw',focus:key,direction:'both',predicate:'',offset:0});setFilter('')
    if(isLinks)search('')
    if(innerWidth<=760)$('#layout').classList.add('no-left','no-right')
  }
  function previous(){
    if(history.length){
      const {term,...prev}=history[history.length-1]
      search(term);setFilter(prev.predicate);go(prev);remember(history.slice(0,-1))
    }else if(file.returnTo){
      if(files().some(f=>f.id===file.returnTo.id))onJump(file.returnTo)
      else toast('Original graph was removed.',true)
    }
  }
  async function expand(key){
    if(busy)return
    const stamp=++latest.current
    working(true)
    try{
      const atRoot=key===scene.focus
      const offset=atRoot&&scene.edges.length>=10&&nav.direction==='both'&&!nav.predicate?
        scene.edges.filter(e=>e.source===key||e.target===key).length:0
      const page=await api.view(ids,{focus:key,limit:10,offset},signal)
      if(stamp!==latest.current||signal.aborted)return
      const merged=combine(scene,page)
      if(merged.nodes.length>70)throw Error('This local graph has reached 70 nodes. Focus a node to continue.')
      if(merged.edges.length===scene.edges.length)toast('All available connections are already visible.')
      else if(page.total>offset+10)toast('More connections are available. Focus the node to browse pages.')
      setScene(merged)
    }catch(e){if(!signal.aborted)toast(e.message,true)}finally{if(stamp===latest.current)working(false)}
  }
  function switchTo(next){
    if(mode===next)return
    remember(stack=>[...stack.slice(-24),{...nav,term}])
    const selected=item?.raw
    go({mode:next,focus:next==='raw'?selected||null:null,direction:'both',predicate:'',offset:0})
    setFilter('');search('')
  }
  function changeTerm(value){
    search(value)
    if(isLinks&&nav.offset)go({...nav,offset:0})
  }
  const results=isLinks?scene.nodes.filter(n=>n.kind==='source'):hits
  const current=scene.offset||0
  return <>
    {createPortal(<div className="rg-tools">
      <div className="rg-s-title"><b>{isLinks?'Link search':'Find nodes'}</b><span className="count">{isLinks?num(scene.total):hits.length===35?'35+':hits.length}</span></div>
      <div className="search"><Icon name="Search" size={15}/><input onChange={e=>changeTerm(e.target.value)} value={term}
        id="rg-search" type="search" maxLength={250} placeholder={isLinks?'Name, link ID, GlobalId':'Name, IRI, GlobalId, #STEP'} aria-label="Search RDF"/></div>
      {!isLinks&&<div className="rg-filter">
        <select id="rg-direction" aria-label="Direction" value={nav.direction} onChange={e=>go({...nav,direction:e.target.value,offset:0})}>
          <option value="both">Both directions</option><option value="out">Outgoing</option><option value="in">Incoming</option>
        </select>
        <form onSubmit={e=>{e.preventDefault();go({...nav,predicate:filter.trim(),offset:0})}}>
          <input type="search" id="rg-predicate" value={filter} maxLength={200} placeholder="Filter predicate" aria-label="Filter predicate"
            onChange={e=>{setFilter(e.target.value);if(!e.target.value)go({...nav,predicate:'',offset:0})}}/>
          <button type="submit" className="icon" title="Apply predicate filter"><Icon name="ListFilter" size={16}/></button>
        </form></div>}
      <div className="rg-results">
        {results.map(n=><button key={n.key} className={'rg-hit '+(item?.key===n.key?'selected':'')} title={n.value}
          onClick={()=>isLinks?choose(n):focus(n.key)}><i className={n.kind}/><span>
          <b>{title(n)}</b><small>{caption(n)||n.short}</small>{group.length>1&&!isLinks&&<small>{group.find(f=>f.id===n.file)?.name}</small>}</span></button>)}
        {!results.length&&!busy&&<p>No results. Try another search.</p>}
      </div>
    </div>,slots.tools)}
    {createPortal(<Inspector {...{item,data:scene,mode,choose,focus,expand,group,files,back,open:onJump}}/>,slots.panel)}
    {createPortal(<div className="rg-top">
      {group.length>1&&<small>{group.length} graphs</small>}
      <a className="icon" id="rg-download" href={api.original(file.id)} title={'Download '+file.name} aria-label="Download current RDF" download><Icon name="Download"/></a>
      {icon('Maximize','Toggle full workspace',()=>{
        const root=$('#layout')
        const restore=root.classList.contains('no-right')&&root.classList.contains('no-left')
        root.classList.toggle('no-right',!restore);root.classList.toggle('no-left',!restore)
      })}
    </div>,slots.barTools)}
    {createPortal(<span>{num(total)} triples · {scene.nodes.length} visible nodes · {scene.edges.length} {isLinks?'links':'edges'}</span>,slots.status)}
    {createPortal(<span>Drag to move · Scroll to zoom · Double-click to focus</span>,slots.hints)}
    <div className="rg-main">
      <div className="rg-bar">
        {icon('ChevronLeft','Back to previous focus',previous,!history.length&&!file.returnTo)}
        <div className="rg-modes">
          <button id="rg-raw" aria-pressed={!isLinks} onClick={()=>switchTo('raw')}>RDF triples</button>
          {hasLinks&&<button id="rg-links" aria-pressed={isLinks} onClick={()=>switchTo('links')}>Links</button>}
        </div>
        <span className="stretch"/>
        <small>{scene.total?current+1:0}–{Math.min(current+limit,scene.total)} of {num(scene.total)} {isLinks?'links':'relations'}</small>
        {icon('ChevronLeft','Previous relations',()=>go({...nav,offset:current-limit}),busy||!current)}
        {icon('ChevronRight','Next relations',()=>go({...nav,offset:current+limit}),busy||current+limit>=scene.total)}
      </div>
      <Canvas data={scene} {...{mode,selection:item,choose,focus,layout,setLayout}}/>
      {busy&&<div className="rg-loading"><i className="spin"/> Loading graph…</div>}
      {!busy&&(error||!scene.nodes.length)&&<div className="rg-empty">{error||'No directed binary links found. Try RDF triples or clear the search.'}</div>}
      {!busy&&!error&&scene.nodes.length>0&&scene.total===0&&<div className="rg-loading">No connections match this filter.</div>}
    </div>
  </>
}

// 复用工作区的左右栏和工具条。独立挂载容器避免切换 IFC 时覆盖上一个视图。
export function mountGraph(ctx){
  const slots={}
  for(const id of ['panel','tools','barTools','status','hints']){
    const slot=document.createElement('div')
    slot.className='rg-slot'
    $('#'+id).append(slot);slots[id]=slot
  }
  $('#tag').textContent=ctx.file.owl?'ifcOWL 4.4':ctx.file.syntax
  const box=document.createElement('div')
  ctx.stage.append(box)
  const root=createRoot(box)
  root.render(<Explorer {...ctx} slots={slots}/>)
  const dispose=()=>queueMicrotask(()=>root.unmount())
  dispose.onFileRemoved=id=>{
    if(ctx.file.id!==id&&(ctx.file.graphs?.includes(id)||ctx.file.run)){
      ctx.onJump({...ctx.file,graphs:ctx.file.graphs?.filter(x=>x!==id),graphNav:null,graphFocus:null})
    }
  }
  return dispose
}
