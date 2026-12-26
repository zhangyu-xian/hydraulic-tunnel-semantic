import {query} from '../containers/api.js'
async function get(url,options) {
  const r = await fetch(url,options)
  const body = await r.json().catch(()=>null)
  if (!r.ok || !body) throw Error(body?.detail || 'Cannot reach the local conversion service.')
  return body
}
export const start = payload => get('/api/conversions'+query(),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
export const status = id => get('/api/conversions/'+id)
export const reportUrl = id => '/api/conversions/'+id+'/report'
export const originalUrl = id => '/api/files/'+id+'/original'
export const readProject = file => get(originalUrl(file.id))
export const report = id => get(reportUrl(id))
