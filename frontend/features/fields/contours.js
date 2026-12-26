// 图例、软件渲染和 WebGL 共用同一色带。先插值归一化标量，再映射颜色。
export const stops=[[42,47,139],[31,116,203],[28,183,201],[80,203,146],[228,218,74],[247,137,49],[189,37,60]]
export const missing=[185,196,209]
const css=c=>'rgb('+c.join(',')+')'
export const gradient='linear-gradient(90deg,'+stops.map(css).join(',')+')'
export const blankColor=css(missing)
export const middleColor=css(stops[3])
export function color(t){
  if(!(t>=0))return missing
  const x=Math.min(1,t)*6,i=Math.min(5,Math.floor(x))
  return stops[i].map((a,k)=>Math.round(a+(stops[i+1][k]-a)*(x-i)))
}
const vec=c=>'vec3('+c.map(v=>v+'.0').join(',')+')/255.0'
export const rampGLSL='vec3 fieldColor(float t){ if(t < -0.001) return '+vec(missing)+'; float x=clamp(t,0.,1.)*6.; '+
  stops.slice(0,-1).map((c,i)=>'if(x<'+(i+1)+'.0) return mix('+vec(c)+','+vec(stops[i+1])+',x-'+i+'.0);').join('')+'return '+vec(stops[6])+';}'

export function connectivity(cell){
  // 梁截面方向节点仅用于定向，不能被算作轴线上的节点。
  return cell[3]==='line'?cell.slice(4,/^(B[23]2|T[23]D3|PIPE[23]2)/.test(cell[2])?7:6):cell.slice(4)
}
export function range(data,visible,nodal,values){
  const seen=nodal?new Set():null
  let count=0,lo=Infinity,hi=-Infinity,low,high,lowCell,highCell
  function add(index,cell){
    const value=values[index]
    if(!Number.isFinite(value))return
    count++
    if(value<lo){lo=value;low=index;lowCell=cell}
    if(value>hi){hi=value;high=index;highCell=cell}
  }
  for(const i of visible){
    if(nodal){
      for(const j of connectivity(data.cells[i])){
        if(!seen.has(j)){seen.add(j);add(j,i)}
      }
    }else add(i,i)
  }
  return {lo,hi,count,total:nodal?seen.size:visible.length,low,high,lowCell,highCell}
}
export function normalized(item,nodal,values,{lo,hi}){
  const n=item.lines?2:3,output=new Float32Array(item.nodeIds.length)
  for(let p=0;p<item.indices.length;p++){
    let missing=false
    for(let k=p*n;k<(p+1)*n;k++){
      const v=values[nodal?item.nodeIds[k]:item.indices[p]]
      if(!Number.isFinite(v)){missing=true;break}
      output[k]=hi===lo ? .5 : Math.min(1,Math.max(0,(v-lo)/(hi-lo)))
    }
    // 任一角节点缺测，整个三角形或线段显示灰色，避免从零虚构场值。
    if(missing)output.fill(-1,p*n,(p+1)*n)
  }
  return output
}
export function fmt(v){
  if(!Number.isFinite(v))return '—'
  if(v===0)return '0'
  if(Math.abs(v)<.0001||Math.abs(v)>=1e6)return v.toExponential(4)
  return String(+v.toPrecision(7))
}
