// 只处理当前子图，不将完整模型装入浏览器。边方向始终来自原三元组。
export const clip=(value,max=22)=>{
  const s=String(value||'').replace(/\s+/g,' ').trim()
  return s.length<=max?s:s.slice(0,max-1)+'…'
}
export const title=n=>n.label||n.short||n.value
export const caption=n=>n.document?n.document+(n.step?' · #'+n.step:''):n.kind==='literal'?
  (n.lang?'@'+n.lang:n.datatype?.split('#').pop()||'Literal'):
  n.kind==='instance'?n.short:n.cls||({blank:'Blank node',iri:'IRI'})[n.kind]||''
export function combine(current,more){
  const nodes=new Map(),edges=new Map()
  for(const page of [current,more]){
    for(const n of page.nodes)nodes.set(n.key,n)
    for(const e of page.edges)edges.set(JSON.stringify([e.file,e.graph,e.source,e.predicate,e.target]),e)
  }
  return {...current,nodes:[...nodes.values()],edges:[...edges.values()]}
}
export function project(rows){
  const nodes=new Map(),edges=[]
  for(const row of rows){
    for(const end of ['source','target']){
      const e=row[end]
      const previous=nodes.get(e.key)
      const kind=previous&&previous.kind!==end?'shared':end
      nodes.set(e.key,{...e,file:row.file,kind,cls:'ls:LinkElement',guid:e.global_id||'',raw:row.key})
    }
    edges.push({source:row.source.key,target:row.target.key,predicate:row.iri,label:row.type,
      raw:row.key,file:row.file,name:row.name})
  }
  return {nodes:[...nodes.values()],edges,focus:''}
}
export function positions(data,mode){
  const points=new Map()
  if(mode==='links'){
    // 合并视图中的中间节点可同时是上一条链接的目标和下一条的来源。
    // 对无环子图按有向层次排列。独立链接和环仍使用双列布局。
    const sources=new Set(data.edges.map(e=>e.source))
    if(data.edges.some(e=>sources.has(e.target))){
      const rank=new Map(data.nodes.map(n=>[n.key,0]))
      for(let i=0;i<data.nodes.length;i++){
        let changed=false
        for(const e of data.edges)if(rank.get(e.target)<=rank.get(e.source)){
          rank.set(e.target,rank.get(e.source)+1);changed=true
        }
        if(!changed){
          const levels=new Map()
          for(const [key,column] of rank){
            if(!levels.has(column))levels.set(column,[])
            levels.get(column).push(key)
          }
          for(const [x,keys] of levels)keys.forEach((key,y)=>points.set(key,{x:x*395,y:(y-(keys.length-1)/2)*110}))
          return points
        }
      }
    }
    data.edges.forEach((e,i)=>{
      for(const [side,x] of [['source',-216],['target',216]])if(!points.has(e[side]))points.set(e[side],{x,y:i*102})
    })
    return points
  }
  const root=data.focus
  points.set(root,{x:0,y:0})
  const others=data.nodes.filter(n=>n.key!==root)
  if(mode==='radial'){
    const r=Math.max(290,others.length*35)
    others.forEach((n,i)=>{
      const a=Math.PI*2*i/others.length
      points.set(n.key,{x:r*Math.cos(a),y:r*Math.sin(a)})
    })
    return points
  }
  // 按邻域距离分层。若页面只有单向关系，也将邻居平分两侧；以箭头表示真实方向。
  const groups=[[],[]]
  const levels=new Map([[root,0]])
  const sides=new Map()
  const todo=[root]
  while(todo.length){
    const here=todo.shift()
    for(const e of data.edges){
      if(e.source!==here&&e.target!==here)continue
      const next=here===e.source?e.target:e.source
      if(levels.has(next))continue
      let side=sides.get(here)??(here===e.source?1:0)
      if(here===root&&groups[side][0]?.length>=Math.ceil(others.length/2))side=1-side
      const level=levels.get(here)
      ;(groups[side][level]??=[]).push(next)
      levels.set(next,level+1);sides.set(next,side);todo.push(next)
    }
  }
  groups.forEach((cols,side)=>cols.forEach((col,idx)=>col.forEach((key,i)=>{
    points.set(key,{x:(side?1:-1)*390*(idx+1),y:(i-(col.length-1)/2)*111})
  })))
  return points
}
