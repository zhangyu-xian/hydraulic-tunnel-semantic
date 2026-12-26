// 组件不直接读写文件。未来把本地服务切换成远程服务时只需要调整此层。
import {query} from '../features/containers/api.js'
async function request(url,options){
  const response=await fetch('/api/files'+url,options)
  if(!response.ok){
    const payload=await response.json().catch(()=>({}))
    throw Error(payload.detail||'Request failed ('+response.status+').')
  }
  return response
}
export const listFiles=()=>request('').then(r=>r.json())
export async function upload(file,previous=null){
  const body=new FormData()
  body.append('file',file)
  return (await request(query()+(previous?'&previous='+encodeURIComponent(previous):''),{method:'POST',body})).json()
}
export const removeFile=id=>request('/'+id,{method:'DELETE'})
export async function load(file, signal, {lineworkOnly = false} = {}) {
  const path = '/' + file.id
  const data = await (await request(path+'/preview', {signal})).json()
  if (data.kind !== 'model') return data

  // 自定义 IFC4.4 以及点线叠加按原路径读取，不将 IFC4.4 冒充为 IFC4.3。
  if (!lineworkOnly && /^IFC4X3(?:_|$)/i.test(data.schema)) {
    const products = data.items
      .filter(i => i.mesh && !i.lines && !i.points)
      .map(({id, box}) => ({id, box}))
    if (products.length) {
      try {
        const {loadSolids} = await import('../features/viewer/ifc/loader.js')
        const source = await (await request(path+'/original', {signal})).arrayBuffer()
        const meshes = await loadSolids(source, products, signal)
        for (const item of data.items) {
          const coords = meshes.get(item.id)
          if (!coords) continue
          item.positions = coords
          item.mesh = [0, coords.length / 3]
        }
        data.triangles = data.items.reduce((sum, item) => sum + (item.mesh?.[1] || 0)/3, 0)
        if (meshes.size < products.length) {
          data.warnings.push('Some solids use the cached preview after the geometry check.')
        }
      } catch (err) {
        if (signal.aborted) throw err
        console.warn('IFC engine fallback', err)
        data.warnings.push('The browser IFC engine was unavailable. Showing the cached geometry.')
      }
    }
  }
  // 只有线、点或缓存中的实体需要公用坐标缓冲。保留同一套交互代码。
  if (data.items.some(item => !item.positions)) {
    data.positions = new Float64Array(await (await request(path+'/geometry', {signal})).arrayBuffer())
  }
  return data
}
