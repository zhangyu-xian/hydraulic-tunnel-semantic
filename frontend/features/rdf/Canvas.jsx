import React,{useLayoutEffect,useRef} from 'react'
import cytoscape from 'cytoscape'
import {Icon} from '../../ui/Workspace.jsx'
import {positions,clip,title,caption} from './layout.js'

const theme={
  iri:['#eaf1ff','#87abdf','#214f87'],literal:['#fff4d9','#e2bd70','#804d13'],
  blank:['#f2edfc','#baa2de','#654198'],instance:['#e0f5f0','#6eb7a9','#125e54'],
  shared:['#f1ebff','#a48bd8','#5f3991'],
  source:['#e6efff','#76a1d7','#184c93'],target:['#e0f5f0','#6eb7a9','#125e54'],
}
const styles=[
  {selector:'node',style:{
    'shape':'round-rectangle','width':182,'height':54,'background-color':'data(fill)',
    'label':'data(text)','color':'data(ink)','border-color':'data(stroke)','border-width':1.35,
    'text-valign':'center','text-halign':'center','font-family':'Arial, sans-serif','font-size':12,
    'text-wrap':'wrap','text-max-width':172,'line-height':1.38,'font-weight':'normal',
  }},
  {selector:'.focus',style:{'background-color':'#10665f','border-color':'#0b554f','color':'#ffffff','font-weight':'bold'}},
  {selector:'edge',style:{width:1.5,'target-arrow-shape':'triangle','arrow-scale':1.06,'line-color':'#91a5ba',
    'target-arrow-color':'#687f99','curve-style':'bezier','control-point-step-size':52,'label':'data(text)',
    'text-background-color':'#f8fafc','text-background-opacity':.98,'text-background-padding':3,
    'font-size':11,'font-family':'Arial, sans-serif','color':'#39536f','text-rotation':'autorotate',
    'loop-direction':'-28deg','loop-sweep':'58deg','text-wrap':'wrap'}},
  {selector:'.chosen',style:{'border-width':3,'border-color':'#018778','underlay-color':'#38b8a0','underlay-opacity':0.16,'underlay-padding':5}},
  {selector:'edge.chosen',style:{'color':'#006d62','line-color':'#008876','target-arrow-color':'#008876','width':2.4,'underlay-opacity':0}},
]

export function Canvas({data,mode,selection,choose,focus,layout,setLayout}){
  const ref=useRef(null),cy=useRef(null),handlers=useRef({})
  handlers.current={choose,focus}
  const fit=()=>{
    const c=cy.current
    if(!c||!c.nodes().length||!ref.current?.clientWidth)return
    c.resize()
    c.fit(c.elements(),34)
    if(c.zoom()>1.38){c.zoom(1.38);c.center()}
  }
  useLayoutEffect(()=>{
    const c=cytoscape({container:ref.current,style:styles,layout:{name:'preset'},minZoom:.06,maxZoom:3.8,
      autounselectify:true,boxSelectionEnabled:false,hideEdgesOnViewport:false})
    cy.current=c
    c.on('tap','node,edge',event=>handlers.current.choose(event.target.data('item')))
    c.on('dbltap','node',event=>handlers.current.focus(event.target.id()))
    const observer=new ResizeObserver(()=>fit())
    observer.observe(ref.current)
    return ()=>{observer.disconnect();cy.current=null;c.destroy()}
  },[])
  useLayoutEffect(()=>{
    const c=cy.current
    const pos=positions(data,mode==='links'?'links':layout)
    const elements=data.nodes.map(n=>{
      const [fill,stroke,ink]=theme[n.kind]||theme.iri
      const raw=title(n)
      const line=clip(n.kind==='instance'&&!n.label?raw.replace(/_\d+$/,''):raw,24)||'""'
      const desc=n.kind==='instance'?
        (n.label?'#'+n.step+' · '+clip(n.short.replace(/_\d+$/,''),18):'#'+n.step):clip(caption(n),25)
      return {data:{id:n.key,fill,stroke,ink,text:line+(desc&&line!==desc?'\n'+desc:''),item:n},
        classes:n.key===data.focus?'focus':'',position:pos.get(n.key)||{x:0,y:0}}
    })
    data.edges.forEach((e,i)=>{
      const text=mode==='links'?clip(e.label,32)+'\n'+e.name:clip(e.label.replace(/^ifc:/,'').replace(/_Ifc\w+$/,''),24)
      elements.push({data:{id:'edge'+i,source:e.source,target:e.target,text,item:e}})
    })
    c.batch(()=>{c.elements().remove();c.add(elements)})
    fit()
  },[data,mode,layout])
  useLayoutEffect(()=>{
    const c=cy.current
    c.elements().removeClass('chosen')
    c.elements().filter(e=>e.data('item')===selection).addClass('chosen')
  },[selection,data])
  function zoom(factor){
    const c=cy.current
    c.zoom({level:c.zoom()*factor,renderedPosition:{x:c.width()/2,y:c.height()/2}})
  }
  return <div className="rg-scene">
    <div ref={ref} id="rg-canvas" role="img" aria-label="Interactive RDF graph"/>
    <div className="rg-legend">{(mode==='links'?[['source','From'],...(data.nodes.some(n=>n.kind==='shared')?[['shared','Shared']]:[]),['target','To']]:
      [['instance','IFC'],['iri','IRI'],['blank','Blank'],['literal','Literal']]).map(([type,label])=>
      <span key={type}><i style={{background:theme[type][1]}}/>{label}</span>)}</div>
    <div className="rg-controls">
      {mode==='raw'&&<select id="rg-layout" aria-label="Graph layout" value={layout} onChange={e=>setLayout(e.target.value)}>
        <option value="layered">Layered</option><option value="radial">Radial</option></select>}
      {[[()=>zoom(1.25),'ZoomIn','Zoom in'],[()=>zoom(.8),'ZoomOut','Zoom out'],[fit,'Scan','Fit graph']].map(([fn,name,tip])=>
        <button key={name} className="icon" title={tip} aria-label={tip} onClick={fn}><Icon name={name}/></button>)}
    </div>
  </div>
}
