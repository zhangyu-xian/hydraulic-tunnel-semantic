import React, {useRef} from 'react'
const logo = '/api/branding/logo'
import {icons} from '../assets/icons.js'
import {$, bytes, esc, fileIcon, icon, modal, toast} from './components.js'

// SVG 内容只来自随程序分发的 Lucide 图标表，文件名交给 React 自动转义。
export function Icon({name, size=18}) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round"
    aria-hidden="true" dangerouslySetInnerHTML={{__html: icons[name]}} />
}
function Button({action, name, title, onClick, id, size}) {
  return <button className="icon" id={id} data-action={action} title={title}
    aria-label={title} onClick={onClick}><Icon name={name} size={size}/></button>
}

function toggleSide(side) {
  const layout = $('#layout')
  layout.classList.toggle('no-'+side)
  if (innerWidth <= 760) layout.classList.add(side==='right'?'no-left':'no-right')
}

function FileList({files, active, onOpen, onOptions, choose}) {
  return <section id="files">
    <div className="sectTitle">
      <strong>Files</strong><span className="count" id="counter">{files.length}</span>
      <span className="stretch"/>
      <Button id="add" name="Plus" title="Add files" onClick={choose}/>
    </div>
    <div id="list">
      {files.map(f => <div className={'entry'+(active?.id===f.id?' active':'')} key={f.id}>
        <button className="entryMain" data-id={f.id} title={f.name} onClick={() => onOpen(f)}>
          <span className={'fileIcon '+f.kind}><Icon size={19}
            name={f.kind==='rdf'?'Waypoints':({IFC:'Box',INP:'Layers',XLSX:'FileSpreadsheet',JSON:'FileJson'})[f.format] || 'Sheet'}/></span>
          <span><b>{f.name}</b><small>{f.conversion?'IFC 4.4':f.format} · {bytes(f.size)}{f.sample?' · Sample':''}</small></span>
        </button>
        <Button action={f.id} name="Ellipsis" title="File options" onClick={() => onOptions(f)}/>
      </div>)}
    </div>
    <button id="drop" onClick={choose}><Icon name="CloudUpload" size={20}/>Drop files here</button>
  </section>
}

export function showFileOptions(f, remove) {
  const dialog=modal('File options','<div class="fileSummary">'+fileIcon(f)+'<b>'+esc(f.name)+'</b></div><p>'+
    (f.sample?'This is a read-only example.':'Removing this copy also clears result indexes and field links using it. Your source file is unchanged.')+
    '</p>'+(f.conversion?'<a class="cv-link" download href="/api/conversions/'+f.conversion+'/report">'+icon('FileJson')+'Download conversion report</a>':'')+
    '<div class="actions"><a class="outline" download href="/api/files/'+f.id+'/original">'+
    icon('Download')+'Download original</a>'+(f.sample?'':'<button id="remove" class="danger outline">Remove copy</button>')+'</div>')
  if (!f.sample) $('#remove').onclick = async e => {
    const button=e.currentTarget
    button.disabled=true
    try {
      await remove()
      dialog.close()
    } catch (err) {
      button.disabled=false
      toast(err.message,true)
    }
  }
}

function help() {
  modal('Workspace guide', `
    <h3>Organize a container</h3><p>Choose a container beside the logo before importing. Match the Container ID to the rules JSON. Use Upload revision for changes to the same document. Open the combined graph or download the complete ZIP from Containers.</p>
    <h3>Bring in your files</h3><p>Drop IFC, INP, RDF, Turtle, OWL, CSV, TSV, XLSX or JSON files anywhere. Each file is copied into this local workspace. Use the file menu to download or remove a copy.</p>
    <h3>Explore a model</h3><p>Drag to orbit, right-drag to pan, and scroll to zoom. Click to inspect. Press F to fit, Esc to clear a selection or exit isolation. Use the eye buttons to show hidden layers.</p>
    <h3>Overlay linework</h3><p>Open a solid model and choose a second IFC under Linework. Only lines and points are added in the same coordinate frame. Verify origins and revisions before comparing.</p>
    <h3>Visualize simulation results</h3><p>Open Semantic Linking → Result fields. Add an INP, a frame CSV and the matching result tables. Check fields, review instance names and warnings, then generate field links. Choose View contours to inspect a component by frame and element set. Select Field graph to explore the metadata.</p>
    <h3>Check finite element sets</h3><p>Import a self-contained Abaqus INP from HyperMesh or Abaqus. Open Semantic Linking → IFC to INP. Choose an IFC revision, set units and check the proposed element sets. Review uncertain assignments before exporting the verified INP and Linkset.</p>
    <h3>Explore an RDF graph</h3><p>Open RDF Graph to convert an IFC4X4 model or explore RDF files together. Search by name, IRI, GlobalId or STEP number. Click a node for details, double-click to focus, or expand its neighbors. In Semantic Linking results, use Open graph to view both source documents and their links.</p>
    <h3>Link IFC objects</h3><p>Open Semantic Linking, upload a rules JSON and add both IFC revisions. Check the filters before choosing Generate links. Select a linked name to inspect it and use View counterpart to switch models.</p>
    <h3>Convert mapped IFC files</h3><p>Choose IFC Conversion to load a project or select an IFC4.3 model with IFC44Semantic data. Check the source, convert and review the report. Conversion requires the mapping data expected by the converter.</p>
    <h3>Preview limits</h3><p>60 MiB per ordinary file. Recognized result CSV files support up to 512 MiB each with a 500-row table preview. Common solids, curves and points only. Review any geometry notices. The viewer does not certify engineering suitability.</p>`)
}

export function Workspace({files, active, onImport, onOpen, onOptions, progress, dragging, containerControl, children}) {
  const picker = useRef(null)
  const choose = () => picker.current.click()
  const change = e => {
    onImport(Array.from(e.target.files))
    e.target.value = ''
  }
  // React 管理外壳。预览区、属性面板与状态栏留给当前视图，避免重绘三维画布。
  return <>
    <header>
      <div className="brand"><img src={logo} width="42" height="42" alt=""/>Hy_tunnel</div>
      <span className="split"/>{containerControl}
      <div className="stretch"/>
      <div className="local"><i/>Local workspace</div>
      <Button name="CircleHelp" id="help" size={20} title="Help" onClick={help}/>
      {children}
      <button id="import" className="primary" disabled={!!progress} onClick={choose}>
        {progress ? <><i className="spin"/>{progress}</> : <><Icon name="Upload" size={17}/>Import files</>}
      </button>
      <input hidden type="file" id="picker" multiple ref={picker} disabled={!!progress}
        accept=".ifc,.inp,.xlsx,.csv,.tsv,.json,.ttl,.rdf,.owl,.nt,.trig,.nq" onChange={change}/>
    </header>
    <div id="layout">
      <aside id="sidebar">
        <FileList files={files} active={active} onOpen={onOpen} onOptions={onOptions} choose={choose}/>
        <div id="tools"/>
      </aside>
      <main>
        <div id="bar">
          <Button name="PanelLeft" action="left" title="Toggle files" onClick={()=>toggleSide('left')}/>
          <span className="divider"/><strong title={active?.name}>{active?.name}</strong>
          <div id="tag"/><div className="stretch"/><div id="barTools"/>
          <Button name="PanelRight" action="right" title="Toggle details" onClick={()=>toggleSide('right')}/>
        </div>
        <div id="stage"/>
      </main>
      <aside id="panel"/>
    </div>
    <footer><div id="status"/><div className="stretch"/><div id="hints"/></footer>
    <div id="curtain" hidden={!dragging}>Drop files to import</div>
    <div id="toasts" aria-live="polite"/>
    <dialog id="dialog"><div id="content"/></dialog>
  </>
}
