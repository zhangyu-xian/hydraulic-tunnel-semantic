// 仅重建在旧预览中已有的实体面。IFC 语义、图层、线和端点继续采用后端记录。
export const circleSegments = 160
export const maxVertices = 8_000_000

export function readTriangles(api, model, products) {
  const requested = new Map(products.map(item => [item.id, item.box]))
  const meshes = new Map()
  let remaining = maxVertices

  // web-ifc 已应用长度单位。变换后从 Y 向上还原到工程坐标的 Z 向上。
  // 变换矩阵按列存储，不要再次除以 1000，也不要对子模型各自平移。
  api.StreamMeshes(model, [...requested.keys()], mesh => {
    const id = mesh.expressID
    const box = requested.get(id)
    if (!box || !mesh.geometries.size() || meshes.has(id)) return
    const parts = []
    const min = [Infinity, Infinity, Infinity]
    const max = [-Infinity, -Infinity, -Infinity]
    let count = 0
    for (let i = 0; i < mesh.geometries.size(); i++) {
      const part = mesh.geometries.get(i)
      const m = part.flatTransformation
      const geometry = api.GetGeometry(model, part.geometryExpressID)
      try {
        const size = geometry.GetIndexDataSize()
        if (!size || size % 3 || count + size > remaining) return
        const vp = geometry.GetVertexData()
        const ip = geometry.GetIndexData()
        const vertices = api.GetVertexArray(vp, geometry.GetVertexDataSize())
        const indices = api.GetIndexArray(ip, size)
        const coords = new Float64Array(3 * size)
        for (let j = 0; j < size; j++) {
          const n = indices[j] * 6
          const x = vertices[n], y = vertices[n+1], z = vertices[n+2]
          const base = j*3
          coords[base]   =  m[0]*x + m[4]*y + m[8]*z + m[12]
          coords[base+1] = -(m[2]*x + m[6]*y + m[10]*z + m[14])
          coords[base+2] =  m[1]*x + m[5]*y + m[9]*z + m[13]
          for (let k = 0; k < 3; k++) {
            const value = coords[base+k]
            if (!Number.isFinite(value)) return
            min[k] = Math.min(min[k], value)
            max[k] = Math.max(max[k], value)
          }
        }
        parts.push(coords)
        count += size
      } finally {
        geometry.delete()
      }
    }
    // 包围盒任一方向差异超过 1 mm，就保留该构件原有的预览几何。
    // 此阈值仅为渲染兼容性检查，不代表工程精度或拓扑一致性。
    if (!count || min.some((v,k) =>
      Math.abs(v-box[0][k]) > 0.001 || Math.abs(max[k]-box[1][k]) > 0.001)) return
    const coords = parts.length === 1 ? parts[0] : new Float64Array(count*3)
    if (parts.length > 1) {
      let n = 0
      for (const part of parts) { coords.set(part, n); n += part.length }
    }
    remaining -= count
    meshes.set(id, coords)
  })
  return meshes
}
