import {Components, IfcLoader} from '@thatopen/components'
import {LogLevel} from 'web-ifc'
import wasmURL from 'web-ifc/web-ifc.wasm?url'
import {circleSegments, readTriangles} from './mesh.js'

// 独立线程处理 IFC4.3，切换模型时可直接终止，避免阻塞主界面。
self.onmessage = async ({data: {source, products}}) => {
  const components = new Components()
  const loader = components.get(IfcLoader)
  let model = -1
  try {
    // 与 npm 锁定的 web-ifc 版本对应。禁用 That Open 的自动 CDN 地址解析。
    await loader.setup({
      autoSetWasm: false,
      wasm: { path: '', absolute: true, logLevel: LogLevel.LOG_LEVEL_OFF },
      customLocateFileHandler: () => new URL(wasmURL, self.location.href).href,
      webIfc: { COORDINATE_TO_ORIGIN: false, CIRCLE_SEGMENTS: circleSegments },
    })
    model = await loader.readIfcFile(new Uint8Array(source))
    if (model < 0) throw Error('Could not open the IFC model.')
    const meshes = readTriangles(loader.webIfc, model, products)
    self.postMessage({meshes}, Array.from(meshes.values(), a => a.buffer))
  } catch (error) {
    self.postMessage({error: String(error?.message || error)})
  } finally {
    if (model >= 0) loader.webIfc.CloseModel(model)
    loader.cleanUp()
    components.dispose()
  }
}
