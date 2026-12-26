import React,{useRef,useState} from 'react'
import {createPortal} from 'react-dom'
import {Icon} from '../../ui/Workspace.jsx'
import {upload} from '../../app/api.js'
import * as api from './api.js'
import './dialog.css'

export function RdfDialog({files,active,publish,onOpen}){
  const panel=useRef(null),pick=useRef(null)
  const [mode,setMode]=useState('ifc'),[selected,select]=useState([]),[source,setSource]=useState('')
  const [busy,setBusy]=useState(''),[error,setError]=useState(''),[runtime,setRuntime]=useState(null)
  const models=files.filter(f=>f.format==='IFC'&&f.schema==='IFC4X4')
  const graphs=files.filter(f=>f.kind==='rdf')
  const activeSource=active?.schema==='IFC4X4'&&active?.format==='IFC'
  const isIFC=mode==='ifc'
  function open(){
    setError('')
    setMode(active?.kind==='rdf'?'rdf':'ifc')
    select(active?.kind==='rdf'?(active.graphs||[active.id]).filter(id=>graphs.some(f=>f.id===id)):[])
    setSource(activeSource?active.id:models[0]?.id||'')
    panel.current.showModal()
    api.engine().then(setRuntime).catch(e=>setError(e.message))
  }
  function tab(value){setMode(value);setError('')}
  async function add(e){
    const picked=Array.from(e.target.files)
    e.target.value=''
    if(!picked.length)return
    setError('')
    if(isIFC)setSource('')
    setBusy('Importing files…')
    const ids=[]
    try{
      for(const file of picked){
        if(!(isIFC?/\.ifc$/i:/\.(ttl|owl|rdf|nt|nq|trig)$/i).test(file.name))throw Error('Choose a supported file.')
        if(file.size>60*1024**2)throw Error('The maximum upload size is 60 MiB per file.')
        const f=await upload(file)
        publish([f])
        if(isIFC){
          if(f.schema!=='IFC4X4'){setSource('');throw Error('This file was imported. Convert it to IFC4X4 with IFC Conversion first.')}
          setSource(f.id)
        }else ids.push(f.id)
      }
    }catch(err){setError(err.message)}finally{
      if(ids.length)select(list=>[...new Set([...ids,...list])])
      setBusy('')
    }
  }
  async function run(){
    setError('')
    try{
      let group
      if(isIFC){
        setBusy('Converting, verifying STEP instances and indexing RDF…')
        const result=await api.convert(source)
        publish([result])
        group=[result]
      }else{
        group=selected.map(id=>graphs.find(g=>g.id===id)).filter(Boolean)
        if(!group.length||group.length>12)throw Error('Select 1 to 12 graph files.')
      }
      panel.current.close()
      onOpen(api.openGraph(group,{graphMode:group.some(g=>g.links)?'links':'raw'}))
    }catch(err){setError(err.message)}finally{setBusy('')}
  }
  return <>
    <button id="rdf" className="outline" aria-label="RDF Graph" title="RDF Graph" onClick={open}><Icon name="Waypoints"/><span>RDF Graph</span></button>
    {createPortal(<dialog id="rdf-dialog" ref={panel} aria-labelledby="rd-title" onCancel={e=>{if(busy)e.preventDefault()}}>
      <div className="rd-row"><span className="rd-mark"><Icon name="Waypoints" size={22}/></span><h2 id="rd-title">RDF Graph</h2>
        <span className="stretch"/><button className="icon" disabled={!!busy} aria-label="Close RDF Graph" onClick={()=>panel.current.close()}><Icon name="X"/></button>
      </div>
      <fieldset disabled={!!busy}>
        <div className="rd-tabs">
          <button id="rd-ifc-tab" aria-pressed={isIFC} onClick={()=>tab('ifc')}>IFC 4.4 to RDF</button>
          <button id="rd-graphs-tab" aria-pressed={!isIFC} onClick={()=>tab('rdf')}>Explore RDF files</button>
        </div>
        <input ref={pick} id="rd-upload" hidden type="file" accept={isIFC?'.ifc':'.ttl,.rdf,.owl,.nt,.trig,.nq'} multiple={!isIFC} onChange={add}/>
        {isIFC?<><p>Convert a complete IFC4X4 model to an ifcOWL instance graph and open it in the workspace.</p>
          <div className="rd-row rd-info"><label htmlFor="rd-source">Source model</label><span className="stretch"/><small>IFC4X4 only</small></div>
          <div className="rd-row rd-inputs"><select id="rd-source" value={source} onChange={e=>setSource(e.target.value)}>
            <option value="">Choose an IFC 4.4 model…</option>{models.map(f=><option key={f.id} value={f.id}>{f.name} · {f.id.slice(0,7)}</option>)}</select>
            <button id="rd-add-ifc" className="outline" onClick={()=>pick.current.click()}><Icon name="Plus" size={16}/>Add IFC</button>
          </div>
          <div className="rd-box">
            <div className="rd-row"><b>ifcOWL · IFC4X4</b><span className="stretch"/><span>Turtle (.ttl)</span></div>
            <small>https://example.org/ifcowl/IFC4X4#</small>
            <p>Each instance is identified by the source file digest, entity class and STEP number. The original IFC stays unchanged.</p>
            <a href="/api/rdf/schema" download><Icon name="Download" size={15}/>Download ontology &amp; schema</a>
          </div>
          {runtime?.available===false?<p className="rd-alert">{runtime.error}</p>:<small>Requires Java 17 or 21 for local conversion. Imports are not fetched online.</small>}
        </>:<>
          <p>Explore up to 12 files together. Shared IRIs connect across files. Blank nodes stay local to their own graph.</p>
          <div className="rd-row rd-info"><b>{selected.length} selected</b><span className="stretch"/>
            <button onClick={()=>select([])}>Clear</button>
            <button id="rd-add-rdf" className="outline" onClick={()=>pick.current.click()}><Icon name="Upload" size={16}/>Add RDF files</button>
          </div>
          <div className="rd-list">{graphs.map(g=><label key={g.id}>
            <input type="checkbox" checked={selected.includes(g.id)} onChange={e=>select(e.target.checked?[...selected,g.id]:selected.filter(id=>id!==g.id))}/>
            <span><b>{g.name}</b><small>{g.syntax} · {g.triples.toLocaleString('en-US')} triples · {g.id.slice(0,7)}</small></span>
          </label>)}{!graphs.length&&<p>Import Turtle, RDF/XML, OWL, N-Triples, TriG or N-Quads to begin.</p>}</div>
        </>}
      </fieldset>
      {error&&<p role="alert" className="rd-alert">{error}</p>}
      <div className="rd-row rd-actions">
        <span className="stretch" role="status">{busy&&<><i className="spin"/> {busy}</>}</span>
        <button className="primary" id="rd-run" disabled={!!busy||(isIFC?(!source||runtime?.available===false):(!selected.length||selected.length>12))} onClick={run}>
          <Icon name="Waypoints" size={16}/>{isIFC?'Convert to RDF':'Open graph'}</button>
      </div>
    </dialog>,document.body)}
  </>
}
