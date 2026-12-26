import React,{useRef,useState} from 'react'
import {createPortal} from 'react-dom'
import {Icon} from '../../ui/Workspace.jsx'
import {upload} from '../../app/api.js'
import * as api from './api.js'
import './containers.css'
import {Delivery} from './Delivery.jsx'

function Document({v,data,revise,files,open}){
  const file=files.find(f=>v.copies.includes(f.id))
  const latest=!data.versions.some(o=>o.previous===v.iri)
  const uses=data.linksets.flatMap(r=>Object.entries(r.documents).filter(([,d])=>d===v.iri).map(([role])=>role))
  const prev=data.versions.filter(d=>v.derived_from.includes(d.iri))
  return <div className="hc-document">
    <span className="hc-type">{v.format}</span>
    <div className="hc-summary">
      <strong title={v.name}>{v.name}</strong>
      <small>{v.available?'v'+v.version:'Missing original'} · {v.sha256.slice(0,12)}{uses.length?' · '+[...new Set(uses)].join(', '):''}</small>
      <details>
        <summary>Identifiers</summary>
        <div>Document <code>{v.document_id}</code></div>
        <div>Version IRI <code>{v.iri}</code></div>
        <div>SHA-256 <code>{v.sha256}</code></div>
        {v.names.length>1&&<div>File names · {v.names.join(', ')}</div>}
        {prev.map(d=><div key={d.iri}>Derived from {d.name} · v{d.version}</div>)}
        {v.previous&&<div>Previous version <code>{v.previous}</code></div>}
      </details>
    </div>
    <div className="hc-controls">
      {file&&v.available&&<button className="outline" onClick={()=>open(file)}>Open</button>}
      {latest&&<button className="outline" onClick={()=>revise(v)}>Upload revision</button>}
    </div>
  </div>
}

export function Containers({files,id,onSelect,onOpen,publish,disabled}){
  const [plan,setPlan]=useState(null)
  const panel=useRef(),picker=useRef(),previous=useRef()
  const [data,show]=useState(null),[names,list]=useState([]),[name,setName]=useState('')
  const [busy,wait]=useState(''),[error,fail]=useState(''),[tab,tabTo]=useState('documents')
  const [choice,choose]=useState(''),[filter,search]=useState('')
  async function work(message,fn){
    fail(''); wait(message)
    try{await fn()}catch(e){fail(e.message)}finally{wait('')}
  }
  function change(cid,create=false){
    work('Opening container…',async()=>{
      const info=create?await api.create(cid):await api.view(cid)
      list(await api.list())
      api.selectContainer(cid);onSelect(cid);show(info)
      choose('');setName('');search('');tabTo('documents')
    })
  }
  function open(file){panel.current.close();onOpen({...file})}
  function revise(v){
    previous.current=v
    picker.current.accept='.'+v.format.toLowerCase()
    picker.current.click()
  }
  function revision(e){
    const f=e.target.files[0]
    e.target.value=''
    if(!f)return
    work('Checking the revision…',async()=>{
      const result=await upload(f,previous.current.iri)
      publish([result]);show(await api.view(id));search('')
    })
  }
  function graph(){
    work('Building the combined graph…',async()=>{
      const file=await api.graph(id)
      publish([file]);open(file)
    })
  }
  const used=new Set(data?.versions.flatMap(v=>v.copies)||[])
  const spare=files.filter(f=>!used.has(f.id)&&!f.container_snapshot&&!f.field_run&&!f.run)
  const shown=data?.versions.filter(v=>[...v.names,v.iri,v.document_id,v.sha256].join(' ').toLowerCase().includes(filter.trim().toLowerCase()))||[]
  const missing=data?.versions.some(v=>!v.available)
  const ready=data&&data.id===id
  return <>
    <button id="containers" disabled={disabled} aria-label="Containers" title={'Containers · '+id}
      onClick={()=>{panel.current.showModal();show(null);change(id,true)}}>
      <Icon name="FolderOpen" size={19}/><span><small>Container</small><b>{id}</b></span><Icon name="ChevronDown" size={14}/>
    </button>
    {createPortal(<dialog ref={panel} id="hc" aria-labelledby="hc-title" className={plan?'icdd-panel':''}
        onClose={()=>setPlan(null)} onCancel={e=>{if(busy||plan){e.preventDefault();if(!busy)setPlan(null)}}}>
      {plan?<Delivery key={plan.ticket} plan={plan} cancel={()=>setPlan(null)} setBusy={wait}
        reload={async()=>{const next=await api.deliveryPlan(id);show(await api.view(id));setPlan(next)}}/>:<>
      <div className="hc-header">
        <div className="hc-row"><span className="hc-logo"><Icon name="Layers3" size={22}/></span><h2 id="hc-title">Containers</h2>
          <div className="stretch"/><button className="icon" aria-label="Close" disabled={!!busy} onClick={()=>panel.current.close()}><Icon name="X"/></button></div>
        <p>Imports and links use the active container. Workspace files remain available across containers.</p>
        <div className="hc-row hc-config">
          <label>Active container<select aria-label="Active container" disabled={!!busy} value={id} onChange={e=>change(e.target.value)}>
            {(names.length?names:[id]).map(n=><option key={n}>{n}</option>)}</select></label>
          <form onSubmit={e=>{e.preventDefault();if(name.trim())change(name.trim(),true)}}>
            <label>New workspace ID<input placeholder="Use the ID in your rules JSON" maxLength={128} disabled={!!busy} value={name} onChange={e=>setName(e.target.value)}/></label>
            <button className="outline" disabled={!!busy||!name.trim()||names.includes(name.trim())}><Icon name="Plus" size={15}/>Create workspace</button>
          </form>
        </div>
        <div className="hc-tabs">
          <button aria-pressed={tab==='documents'} onClick={()=>tabTo('documents')}>Document versions <b>{data?.versions.length||0}</b></button>
          <button aria-pressed={tab==='links'} onClick={()=>tabTo('links')}>Linksets <b>{data?.linksets.length||0}</b></button>
        </div>
      </div>
      {error&&<div role="alert" className="hc-alert">{error}</div>}
      <div className="hc-body"><fieldset disabled={!!busy}>
        {ready&&tab==='documents'&&<>
          <div className="hc-row hc-tools">
            <input type="search" placeholder="Find a name, IRI or SHA-256" aria-label="Find a document" value={filter} onChange={e=>search(e.target.value)}/>
            <select aria-label="Workspace file" value={choice} onChange={e=>choose(e.target.value)}>
              <option value="">Choose a workspace file…</option>
              {spare.map(f=><option key={f.id} value={f.id}>{f.name} · {f.id.slice(0,7)}</option>)}
            </select>
            <button className="outline" disabled={!choice} onClick={()=>work('Adding file…',async()=>{
              show(await api.attach(id,choice));choose('');search('')
            })}>Add file</button>
          </div>
          <p>Use Upload revision for changes to an existing document. Earlier links keep their original versions.</p>
          <input hidden ref={picker} type="file" onChange={revision}/>
          {shown.length?shown.map(v=><Document key={v.iri} {...{v,data,revise,files,open}}/>):
            <div className="hc-empty"><Icon name="Files" size={30}/>{filter?'No matching documents.':'Import files or add an existing workspace file to this container.'}</div>}
        </>}
        {ready&&tab==='links'&&<>
          <p>Linksets share document versions. Identical pairs from repeated runs appear once per linkset.</p>
          {data.linksets.map(r=><div key={r.iri} className="hc-set">
            <div className="hc-row"><Icon name="Link2"/><strong>{r.name}</strong><span className="stretch"/><b>{r.count.toLocaleString()} links</b></div>
            {Object.entries(r.documents).map(([role,d])=>{
              const v=data.versions.find(x=>x.iri===d)
              return <div className="hc-use" key={role}><code>{role}</code><span>{v?.name} · v{v?.version}</span></div>
            })}
            <small>{r.iri}{r.migrated?' · Rebuilt from saved pairs':''}</small>
          </div>)}
          {!data.linksets.length&&<div className="hc-empty"><Icon name="Link2" size={30}/>Use Semantic Linking to generate the first linkset.</div>}
        </>}
      </fieldset></div>
      {missing&&<div className="hc-alert">A source copy is missing. Reimport the exact file to enable export.</div>}
      <div className="hc-actions hc-row">
        {busy?<span role="status">{busy}</span>:ready&&<>
          <a className="outline" download href={api.download('index',id)}><Icon name="Download" size={15}/>Index.rdf</a>
          {!missing&&<a className="outline" download title="Includes all file versions, linksets and reports" href={api.download('archive',id)}><Icon name="Download" size={15}/>Export ZIP</a>}
          <span className="stretch"/><button className="outline" onClick={graph}><Icon name="Waypoints" size={16}/>Open combined graph</button>
          <button id="create-icdd" className="primary" disabled={missing||!data.versions.length}
            title="Preview files and create an ICDD delivery"
            onClick={()=>work('Preparing delivery preview…',async()=>setPlan(await api.deliveryPlan(id)))}>
            <Icon name="FileBox" size={17}/>Create ICDD</button></>}
      </div>
      </>}
    </dialog>,document.body)}
  </>
}
