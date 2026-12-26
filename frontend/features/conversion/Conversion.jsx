import React,{useEffect,useRef,useState} from 'react'
import {createPortal} from 'react-dom'
import {Icon} from '../../ui/Workspace.jsx'
import {toast} from '../../ui/components.js'
import {upload} from '../../app/api.js'
import * as api from './api.js'
import {fresh,isSource,loadProject,downloadProject,payload,resolve} from './project.js'
import {Settings} from './Settings.jsx'
import {Result} from './Result.jsx'
import './conversion.css'

const key='hy-tunnel-running-conversion'
const running = job => ['running','queued'].includes(job?.status)
export function Conversion({files,active,publish,onOpen}) {
  const dialog=useRef(null), load=useRef(null), add=useRef(null), panel=useRef(null)
  const [draft,setDraft]=useState(null)
  const [job,setJob]=useState(null)
  const [showResult,show]=useState(false)
  const [error,setError]=useState('')
  const [busy,setBusy]=useState('')
  const [notice,setNotice]=useState(false)
  const [following,follow]=useState(()=>localStorage.getItem(key))
  const [retry,setRetry]=useState(0)
  const working=running(job)||!!following
  const projects=files.filter(f=>f.role==='project')
  const source=active && isSource(active) && !active.sample ? active : null
  const result=showResult && !!job

  // 弹窗关闭不取消任务，刷新浏览器后只恢复正在跟踪的任务 ID。
  useEffect(()=>{
    if (!following) return
    let stopped=false, timer
    async function poll(){
      try {
        const row=await api.status(following)
        if (stopped) return
        setJob(row)
        setError('')
        if (running(row)) timer=setTimeout(poll,850)
        else {
          localStorage.removeItem(key)
          follow(null)
          if (row.file) publish([row.file])
          if (!dialog.current?.open) {
            setNotice(true)
            toast(row.status==='failed'?'IFC task stopped. Open IFC Conversion for details.':row.file?'IFC4.4 added to Files.':'Source check passed.',row.status==='failed')
          }
        }
      } catch(e) {
        if (stopped) return
        setError(e.message)
        if (e.message==='Conversion not found.') {
          follow(null);setJob(null);localStorage.removeItem(key)
        } else setRetry(n=>n+1)
      }
    }
    poll()
    return ()=>{stopped=true;clearTimeout(timer)}
  },[following,publish])

  function open(){
    if (!draft) setDraft(fresh(source))
    if (working || notice) show(true)
    if (!working) setError('')
    setNotice(false)
    dialog.current.showModal()
  }
  function change(fields){setDraft(old=>({...old,...fields}));setError('')}
  function reset(){setDraft(fresh(source));setError('');setJob(null);show(false)}
  function move(value){show(value);setError('');panel.current?.scrollTo(0,0)}
  async function project(file,local=false) {
    if (!file) return
    try {
      setBusy('Loading project…')
      const obj=local ? JSON.parse((await file.text()).replace(/^\uFEFF/,'')) : await api.readProject(file)
      setDraft(loadProject(obj,files,file.name))
      setJob(null);move(false)
    } catch(e) {setError(e.message)}
    finally {setBusy('')}
  }
  async function importMore(list){
    const added=[], errors=[]
    for (const [i,file] of list.entries()) {
      setBusy('Importing '+(i+1)+' / '+list.length)
      try {added.push(await upload(file))}
      catch(e){errors.push(file.name+' — '+e.message)}
    }
    publish(added)
    const all=[...added,...files]
    setDraft(old=>{
      const candidates=added.filter(isSource)
      const base=!old.project && !old.refs.input_ifc && candidates.length===1 ? {...old,...fresh(candidates[0])} : old
      return resolve(base,all)
    })
    setBusy('');setError(errors.join(' · '))
  }
  async function run(action){
    try {
      setBusy('Submitting…')
      const row=await api.start({...payload(draft,files),action})
      localStorage.setItem(key,row.id)
      setJob(row);move(true);follow(row.id);setRetry(0)
    } catch(e) {setError(e.message)}
    finally {setBusy('')}
  }
  function save(){
    try {downloadProject(draft,files);setError('')}catch(e){setError(e.message)}
  }
  const close=()=>dialog.current.close()
  const view=()=>{close();onOpen(job.file)}
  return <>
    <button id="conversion" className="outline" onClick={open} title="IFC Conversion" aria-label="IFC Conversion">
      {working?<i className="spin"/>:<Icon name="RefreshCcw" size={16}/>}<span>IFC Conversion</span>{notice&&<i className="cv-dot"/>}
    </button>
    {createPortal(<dialog ref={dialog} id="conversion-panel" aria-labelledby="cv-title" onCancel={e=>{if(busy)e.preventDefault()}}>
      <div className="cv-title">
        <div className="cv-symbol"><Icon name="RefreshCcw" size={21}/></div>
        <div><h2 id="cv-title">IFC Conversion</h2><small>IFC 4.3 <span>→</span> IFC 4.4 · IFC4X4</small></div>
        <div className="stretch"/>
        <button className="icon" title="Close" aria-label="Close conversion" disabled={!!busy} onClick={close}><Icon name="X"/></button>
      </div>
      <div className="cv-body" ref={panel}>
        {draft && !result && <>
          <div className="cv-config">
            <button className="outline" disabled={!!busy||working} onClick={()=>load.current.click()}><Icon name="FolderOpen" size={16}/>Load project</button>
            {projects.length>0 && <select aria-label="Load a workspace project" value="" disabled={!!busy||working} onChange={e=>project(projects.find(f=>f.id===e.target.value))}>
              <option value="">Workspace projects</option>{projects.map(f=><option key={f.id} value={f.id}>{f.name} · {f.id.slice(0,6)}</option>)}
            </select>}
            <div className="stretch"/>
            <button className="cv-link" onClick={save} disabled={!!busy}><Icon name="Download" size={15}/>Save project.json</button>
          </div>
          <fieldset disabled={!!busy||working}>
            <Settings files={files} draft={draft} change={change} reset={reset} add={()=>add.current.click()}/>
          </fieldset>
        </>}
        {result && <Result key={job.id} job={job} working={working} view={view} available={files.some(f=>f.id===job.file?.id)}/>}
      </div>
      <input hidden type="file" id="cv-project" ref={load} accept=".json" onChange={e=>{project(e.target.files[0],true);e.target.value=''}}/>
      <input hidden type="file" id="cv-add" multiple ref={add} accept=".ifc,.json" onChange={e=>{importMore([...e.target.files]);e.target.value=''}}/>
      {error && <div className="cv-error" role="alert">{error}</div>}
      <div className="cv-actions">
        {!result && <small><Icon name="CheckCheck" size={16}/>Strict EXPRESS validation</small>}
        {busy && <small role="status">{busy}</small>}
        {result && !working && <button className="outline" onClick={()=>move(false)}>Edit settings</button>}
        <div className="stretch"/>
        {retry>0 && following && <button className="outline" onClick={()=>{const id=following;follow(null);setRetry(0);setTimeout(()=>follow(id),100)}}>Reconnect</button>}
        {working ? <button className="outline" onClick={close}>Close</button>
          : result && (job.action!=='check' || job.status!=='succeeded' || !draft?.refs.input_ifc)
            ? <button className="primary" onClick={reset}>New conversion</button>
            : <>
              {!result && <button id="cv-check" className="outline" disabled={!!busy} onClick={()=>run('check')}>Check source</button>}
              <button id="cv-run" className="primary" disabled={!!busy} onClick={()=>run('convert')}>Convert to IFC 4.4<Icon name="ChevronRight" size={15}/></button>
            </>}
      </div>
    </dialog>,document.body)}
  </>
}
