import React, {useCallback, useEffect, useLayoutEffect, useRef, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Containers} from '../features/containers/Containers.jsx'
import {activeContainer} from '../features/containers/api.js'
import {RdfDialog} from '../features/rdf/RdfDialog.jsx'
import {Linking} from '../features/linking/Linking.jsx'
import {Conversion} from '../features/conversion/Conversion.jsx'
import * as api from './api.js'
import {Workspace, showFileOptions} from '../ui/Workspace.jsx'
import {$, esc, icon, toast} from '../ui/components.js'
import '../ui/base.css'
import '../features/viewer/viewer.css'
import '../features/table/data.css'

// UI 和预览器之间只传递文件与生命周期。进入对应视图时才加载模块。
const modules = {
  rdf: async () => (await import('../features/rdf/Graph.jsx')).mountGraph,
  unrendered: async () => ({stage,file}) => {
    stage.innerHTML='<div class="loading">'+icon('FileBox')+'<span>No supported preview geometry. '+(file.conversion?'Download the validated model from File options.':'The source is still available for Semantic Linking and IFC Conversion.')+'</span></div>'
    $('#tag').textContent=file.schema
    return ()=>{}
  },
  mesh: async () => (await import('../features/mesh/MeshView.jsx')).mountMesh,
  model: async () => (await import('../features/viewer/viewer.js')).viewer,
  table: async () => (await import('../features/table/table.js')).table,
  json: async () => (await import('../features/json/json.js')).jsonView,
}

function App() {
  const [container,setContainer]=useState(activeContainer)
  const [files, setFiles] = useState([])
  const [active, setActive] = useState(null)
  const [progress, setProgress] = useState('')
  const [dragging, setDragging] = useState(false)
  const catalog = useRef([])
  const session = useRef(null)
  const busy = useRef(false)

  useLayoutEffect(() => { catalog.current = files }, [files])

  useEffect(() => {
    let live = true
    const test = document.createElement('div')
    test.style.cssText = 'display:flex;position:absolute;flex-direction:column;row-gap:1px'
    test.innerHTML = '<span></span><span></span>'
    document.body.append(test)
    if (!test.scrollHeight) document.body.classList.add('legacy')
    test.remove()
    if (innerWidth <= 1100) $('#layout').classList.add('no-right')
    api.listFiles().then(rows => {
      if (!live) return
      const last = localStorage.getItem('hy-tunnel-file')
      setFiles(rows)
      setActive(rows.find(f => f.id === last) || rows[0] || null)
    }).catch(e => toast('Could not open the local workspace. ' + e.message, true))
    return () => { live = false }
  }, [])

  useLayoutEffect(() => {
    if (!active) return
    const job = new AbortController()
    const {signal} = job
    const stage = $('#stage')
    localStorage.setItem('hy-tunnel-file', active.id)
    if (innerWidth <= 760) $('#layout').classList.add('no-left','no-right')
    for (const id of ['tag','barTools','tools','panel','status','hints']) $('#'+id).textContent = ''
    stage.innerHTML = '<div class="loading"><i class="spin"></i>Loading preview…</div>'

    // 并发读取预览和模块，快速切换时禁止旧请求覆盖新页面。
    Promise.all([api.load(active, signal), modules[active.kind]()])
      .then(([data, mount]) => {
        if (signal.aborted) return
        stage.textContent = ''
        session.current = mount({
          file: active, data, signal, stage, publish, files: () => catalog.current, load: api.load, onJump: setActive,
        })
        document.title = active.name + ' · Hy_tunnel'
      })
      .catch(e => {
        if (signal.aborted) return
        stage.innerHTML = '<div class="loading">'+icon('TriangleAlert')+'<span>'+esc(e.message)+'</span></div>'
        toast(e.message, true)
      })

    return () => {
      job.abort()
      session.current?.()
      session.current = null
    }
  }, [active])

  const importFiles = useCallback(async list => {
    if (!list.length || busy.current) return
    busy.current = true
    const added = []
    try {
      for (const [i, file] of list.entries()) {
        setProgress('Importing ' + (i+1) + ' / ' + list.length)
        try {
          if (file.size > (/\.(csv|tsv)$/i.test(file.name)?512:60)*1024**2) throw Error('Maximum size is 60 MiB or 512 MiB for result tables.')
          added.push(await api.upload(file))
        } catch (e) {
          toast(file.name + ' — ' + e.message, true)
        }
      }
      if (added.length) {
        setFiles(old => [...added, ...old])
        setActive(added[0])
        toast(added.length+' file'+(added.length===1?'':'s')+' imported')
      }
    } finally {
      busy.current = false
      setProgress('')
    }
  }, [])

  useEffect(() => {
    let depth = 0
    const handlers = {
      dragenter(e) {
        if (e.dataTransfer.types.includes('Files')) {
          depth++
          setDragging(true)
        }
      },
      dragleave() { if (--depth <= 0) {depth = 0; setDragging(false)} },
      dragover(e) { e.preventDefault() },
      drop(e) {
        e.preventDefault()
        depth = 0
        setDragging(false)
        importFiles(Array.from(e.dataTransfer.files))
      },
    }
    for (const [event, handler] of Object.entries(handlers)) window.addEventListener(event, handler)
    return () => {
      for (const [event, handler] of Object.entries(handlers)) window.removeEventListener(event, handler)
    }
  }, [importFiles])

  const publish=useCallback(added=>{
    setFiles(old=>[...added.filter(f=>!old.some(o=>o.id===f.id)),...old])
  },[])

  function options(file) {
    showFileOptions(file, async () => {
      await api.removeFile(file.id)
      const remaining = catalog.current.filter(f => f.id !== file.id)
      setFiles(remaining)
      setActive(current => current?.id === file.id ? remaining[0] : current)
      session.current?.onFileRemoved?.(file.id)
    })
  }

  const containerControl=<Containers id={container} files={files} onSelect={setContainer}
    onOpen={setActive} disabled={!!progress} publish={publish}/>
  return <Workspace containerControl={containerControl} files={files} active={active} progress={progress} dragging={dragging}
    onOpen={file => setActive({...file})} onOptions={options} onImport={importFiles}>
    <Conversion files={files} active={active} publish={publish} onOpen={setActive}/>
    <Linking key={container} container={container} files={files} active={active} publish={publish} onOpen={setActive}/>
    <RdfDialog files={files} active={active} publish={publish} onOpen={setActive}/>
  </Workspace>
}

createRoot(document.getElementById('root')).render(<App />)
