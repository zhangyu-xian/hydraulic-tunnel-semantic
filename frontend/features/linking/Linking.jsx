import React,{useRef,useState} from 'react'
import {createPortal} from 'react-dom'
import {Icon} from '../../ui/Workspace.jsx'
import {upload} from '../../app/api.js'
import * as api from './api.js'
import {linkset,openGraph} from '../rdf/api.js'
import {binding} from './model.js'
import {Results} from './Results.jsx'
import {MeshLinking} from '../mesh/MeshLinking.jsx'
import {FieldLinking} from '../fields/FieldLinking.jsx'
import './linking.css'

function Filter({value}){
  return <><b>{value.entity}</b>{Object.entries(value).filter(([k])=>k!=='entity').map(([k,v])=>
    <small key={k}>{k} = {v}</small>)}</>
}

function Setup({info,selected,choose}){
  const {plan}=info
  return <>
    <div className="lk-row lk-wrap lk-space"><b>{plan.container_id} / {plan.linkset.id}</b>
      <small>Directed binary links · GlobalId identifiers</small></div>
    <div className="lk-docs">{['from','to'].map(side=>{
      const {alias,spec,valid,note,file}=binding(info,selected,side)
      return <div className="lk-doc" key={side}>
        <div className="lk-row lk-wrap lk-space"><label htmlFor={'lk-'+side}>{side==='from'?'From':'To'} · {alias}</label>
          <span className={valid&&spec.sha256?'lk-ok':'lk-warn'}>{note}</span></div>
        <small title={spec.filename}>Expected · {spec.filename}</small>
        <select id={'lk-'+side} value={selected[side]} onChange={e=>choose({...selected,[side]:e.target.value})}>
          <option value="">Select an IFC file…</option>
          {info.files.map(f=><option key={f.id} value={f.id}>{f.name} · {f.id.slice(0,7)}</option>)}
        </select>
        <small title={file?.sha256||spec.sha256}>{file?.schema||'IFC'}{file?' · '+file.sha256.slice(0,16)+'…':spec.sha256?' · Expected '+spec.sha256.slice(0,16)+'…':''}</small>
      </div>
    })}</div>
    {selected.from&&selected.from===selected.to&&<p className="lk-warn">Choose two different workspace files.</p>}
    <div className="lk-row lk-wrap lk-space"><b>Matching rules ({plan.rules.length})</b><small>Exact match · one to one</small></div>
    <div className="lk-scroll"><table><thead><tr><th>Rule</th><th>From filter</th><th>To filter</th><th>Match by</th></tr></thead>
      <tbody>{plan.rules.map(r=><tr key={r.id}><td>{r.id}</td><td><Filter value={r.from_filter}/></td>
        <td><Filter value={r.to_filter}/></td><td><span className="lk-key">{r.match_by}</span></td></tr>)}</tbody></table></div>
  </>
}

export function Linking({files,active,publish,onOpen,container}){
  const panel=useRef(null), json=useRef(null), models=useRef(null), body=useRef(null)
  const [tab,setTab]=useState('setup'), [busy,setBusy]=useState(''), [error,setError]=useState('')
  const [key,setKey]=useState(''), [info,setInfo]=useState(null), [selected,choose]=useState({})
  const [report,setReport]=useState(null), [runs,setRuns]=useState([])
  const choices=files.filter(f=>f.format==='JSON')
  const ready=info&&info.plan.container_id===container&&info.origin.id===key&&selected.from!==selected.to&&
    ['from','to'].every(side=>binding(info,selected,side).valid)

  function show(name){
    setTab(name);setError('')
    if(body.current)body.current.scrollTop=0
  }
  async function work(message,fn){
    setError('');setBusy(message)
    try{ await fn() }catch(e){ setError(e.message) }finally{ setBusy('') }
  }
  async function inspect(id){
    setInfo(null);choose({});setKey(id)
    if(!id)return
    const data=await api.inspect(id)
    setInfo(data);choose(data.selected)
  }
  function setup(){
    show('setup')
    const rules=choices.filter(f=>f.role==='linkset_rules')
    const id=choices.some(f=>f.id===key)?key:active?.role==='linkset_rules'?active.id:rules.length===1?rules[0].id:''
    work('Checking files…',()=>inspect(id))
  }
  function open(e){
    panel.current.showModal()
    if(e.currentTarget.dataset.fields||active?.result_role){delete e.currentTarget.dataset.fields;show('fields');return}
    if(active?.kind==='mesh'||tab==='mesh'){show('mesh');return}
    if(tab==='results'&&report)return
    if(tab==='history')history()
    else setup()
  }
  function history(){
    show('history')
    work('Loading saved linksets…',async()=>setRuns(await api.history()))
  }
  function add(e,isRules){
    const picked=Array.from(e.target.files)
    e.target.value=''
    if(!picked.length)return
    work(isRules?'Checking rules…':'Importing IFC files…',async()=>{
      // 上传失败时清除先前的预览，避免误执行上一次的规则。
      setInfo(null);choose({})
      if(isRules)setKey('')
      let id=isRules?'':key
      for(const f of picked){
        if(!(isRules?/\.json$/i:/\.ifc$/i).test(f.name))throw Error(isRules?'Choose a .json file.':'Choose .ifc files.')
        const copy=await upload(f)
        publish([copy])
        if(isRules)id=copy.id
      }
      await inspect(id)
    })
  }
  function load(fn){
    work('Loading results…',async()=>{setReport(await fn());show('results')})
  }
  function graph(){
    work('Indexing Index.rdf and Linkset.rdf…',async()=>{
      const group=await linkset(report.summary.id)
      publish(group)
      panel.current.close()
      onOpen(openGraph(group,{graphMode:'links'}))
    })
  }
  function generate(){
    if(!ready)return
    work('Matching IFC objects…',async()=>{setReport(await api.generate(key,selected,info.origin.sha256));show('results')})
  }
  function remove(run){
    if(!window.confirm('Delete this saved result? Uploaded files and saved INP copies will be kept.'))return
    work('Removing result…',async()=>{
      await api.remove(run.id)
      setRuns(list=>list.filter(x=>x.id!==run.id))
      if(report?.summary.id===run.id)setReport(null)
    })
  }
  return <>
    <button className="outline" title="Semantic Linking" aria-label="Semantic Linking" id="linking" onClick={open}>
      <Icon name="Link2" size={18}/><span>Semantic Linking</span></button>
    {createPortal(<dialog id="linking-panel" ref={panel} aria-labelledby="lk-title" onCancel={e=>{if(busy)e.preventDefault()}}>
      <div className="lk-head">
        <div className="lk-row"><span className="lk-symbol"><Icon name="Link2" size={21}/></span>
          <h2 id="lk-title">Semantic Linking</h2><div className="stretch"/>
          <button className="icon" aria-label="Close" disabled={!!busy} onClick={()=>panel.current.close()}><Icon name="X"/></button></div>
        <div className="lk-tabs">{[['setup','Rules & files',setup],['mesh','IFC to INP',()=>show('mesh')],['fields','Result fields',()=>show('fields')],['results','Results',()=>show('results')],['history','Saved linksets',history]].map(([name,label,fn])=>
          <button id={'lk-tab-'+name} disabled={!!busy||(name==='results'&&!report)} key={name} aria-pressed={tab===name} onClick={fn}>{label}</button>)}</div>
      </div>
      <div className="lk-body" ref={body}>
        {tab==='fields'&&<FieldLinking key={active?.id} {...{files,active,work,publish,busy}}
          linkedMesh={report?.summary.kind==='mesh'&&report.summary.container_id===container?{id:report.documents.solver_model.file_id,container:report.summary.container_id}:null} open={f=>{panel.current.close();onOpen(f)}}/>}
        {tab==='mesh'&&<MeshLinking key={active?.id} {...{files,active,work,publish,busy}} done={r=>{setReport(r);show('results')}}/>}
        {tab==='setup'&&<fieldset disabled={!!busy}>
          <div className="lk-row lk-wrap lk-space"><label htmlFor="lk-choice">Rules JSON</label>
            <small>{files.filter(f=>f.format==='IFC'&&!f.sample).length} imported IFC files</small></div>
          <div className="lk-row lk-wrap">
            <select id="lk-choice" value={key} onChange={e=>work('Checking rules…',()=>inspect(e.target.value))}>
              <option value="">Choose a workspace JSON…</option>
              {choices.map(f=><option key={f.id} value={f.id}>{f.name} · {f.id.slice(0,7)}</option>)}</select>
            <input hidden id="lk-json" type="file" accept=".json,application/json" ref={json} onChange={e=>add(e,true)}/>
            <button className="outline" id="lk-upload" onClick={()=>json.current.click()}><Icon name="Upload" size={15}/>Upload rules JSON</button>
            <input hidden id="lk-ifc" type="file" accept=".ifc" ref={models} multiple onChange={e=>add(e,false)}/>
            <button className="outline" id="lk-add" onClick={()=>models.current.click()}><Icon name="Plus" size={16}/>Add IFC files</button>
          </div>
          {info&&info.plan.container_id!==container&&<p className="lk-warn">The rules specify {info.plan.container_id}. Close this window and choose or create that container beside the logo before generating links.</p>}
          {info?<Setup info={info} selected={selected} choose={choose}/>:<div className="lk-empty">
            <Icon name="FileJson" size={32}/><b>Link two IFC models</b>
            <p>Upload a rules JSON or choose one from the workspace.<br/>Add both IFC files, then check their revisions and matching rules.</p>
          </div>}
        </fieldset>}
        {tab==='results'&&report&&<Results graph={graph} busy={!!busy} key={report.summary.id} report={report} files={files} onOpen={f=>{panel.current.close();onOpen(f)}}/>}
        {tab==='history'&&<div className="lk-history">
          {!runs.length&&!busy&&<div className="lk-empty"><b>No saved linksets yet</b><p>Each generation is saved here with its own report.</p></div>}
          {runs.map(run=><div className="lk-row" key={run.id}>
            <button className="lk-run" disabled={!!busy} onClick={()=>load(()=>api.result(run.id))}>
              <div><b>{run.container_id} / {run.linkset_id}</b><small>{new Date(run.created).toLocaleString()} · {run.id.slice(0,8)}</small></div>
              <span>{run.link_count} links · {run.issue_count} to review</span><Icon name="ChevronRight"/></button>
            <button className="icon" title="Delete saved result" disabled={!!busy} onClick={()=>remove(run)}><Icon name="Trash2" size={16}/></button>
          </div>)}
        </div>}
      </div>
      {error&&<div className="lk-error" role="alert"><Icon name="TriangleAlert" size={16}/>{error}</div>}
      {(tab==='setup'||busy)&&<div className="lk-foot lk-row lk-wrap">
        <span className="stretch" role="status">{busy?<><i className="spin"/> {busy}</>:'Only unique pairs are linked. Source files stay unchanged.'}</span>
        {tab==='setup'&&<button className="primary" id="lk-generate" disabled={!!busy||!ready} onClick={generate}>
          <Icon name="Link2" size={17}/>Generate links</button>}
      </div>}
    </dialog>,document.body)}
  </>
}
