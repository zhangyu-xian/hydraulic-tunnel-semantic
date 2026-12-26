// 同一时刻只处理当前文件。结果按本文件内的 STEP 编号查找，不跨模型复用。
export async function loadSolids(source, products, signal) {
  if (signal.aborted) throw new DOMException('Request cancelled','AbortError')
  const worker = new Worker(new URL('./loader.worker.js', import.meta.url), {type: 'module'})
  let stop, timer
  try {
    return await new Promise((resolve, reject) => {
      stop = () => reject(signal.reason)
      signal.addEventListener('abort', stop, {once: true})
      timer = setTimeout(() => reject(Error('IFC worker timed out.')), 45000)
      worker.onmessage = ({data}) => data.error ? reject(Error(data.error)) : resolve(data.meshes)
      worker.onerror = event => reject(Error(event.message || 'IFC worker unavailable.'))
      worker.postMessage({source, products}, [source])
    })
  } finally {
    clearTimeout(timer)
    signal.removeEventListener('abort', stop)
    worker.terminate()
  }
}
