// 预览索引与求解器编号分离。单元的所有节点仍在原始 cells 中，高阶面按角节点显示。
const faces={
  hex:[[0,3,2,1],[4,5,6,7],[0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7]],
  wedge:[[0,2,1],[3,4,5],[0,1,4,3],[1,2,5,4],[2,0,3,5]],
  tet:[[0,2,1],[0,1,3],[1,2,3],[2,0,3]],
  pyramid:[[0,3,2,1],[0,1,4],[1,2,4],[2,3,4],[3,0,4]],
  tri:[[0,1,2]],quad:[[0,1,2,3]],
}
const palette=['#4ca7a3','#bd803b','#5089b7','#7264ad','#a8b7c5','#208d87','#cb7758']
export function surface({cells,nodes,types},indices){
  const skin=new Map(),byType=new Map(),colors=Object.keys(types)
  const append=(i,kind,points)=>{
    const t=cells[i][2]
    if(!byType.has(t))byType.set(t,{
      index:byType.size,color:palette[colors.indexOf(t)%palette.length],
      box:[[Infinity,Infinity,Infinity],[-Infinity,-Infinity,-Infinity]],coords:[],indices:[],nodeIds:[],[kind]:[0,0],
    })
    const item=byType.get(t)
    item.indices.push(i)
    for(const n of points){
      item.nodeIds.push(n)
      for(let k=0;k<3;k++){
        const v=nodes[n][k+2]
        item.coords.push(v)
        item.box[0][k]=Math.min(item.box[0][k],v)
        item.box[1][k]=Math.max(item.box[1][k],v)
      }
      item[kind][1]++
    }
  }
  const emit=(i,ns)=>{
    append(i,'mesh',ns.slice(0,3))
    if(ns.length===4)append(i,'mesh',[ns[0],ns[2],ns[3]])
  }
  // 只提取可见单元集合的外表面，隔离 ELSET 后重新计算，不会丢失集合间界面。
  for(const i of indices){
    const c=cells[i],type=c[2],shape=c[3]
    if(shape==='line'){
      append(i,'lines',[c[4],c[5]])
      if(c.length>6&&/^(B[23]2|T[23]D3|PIPE[23]2)/.test(type))append(i,'lines',[c[5],c[6]])
    }
    for(const positions of faces[shape]||[]){
      const ns=positions.map(k=>c[k+4])
      if(shape==='tri'||shape==='quad'){emit(i,ns);continue}
      const key=[...ns].sort((a,b)=>a-b).join('/')
      if(skin.has(key))skin.delete(key)
      else skin.set(key,[i,ns])
    }
  }
  for(const [i,ns] of skin.values())emit(i,ns)
  return Array.from(byType.values())
}
