import {fieldMaterial,setScalars} from '../fields/materials.js'
import {
  BufferGeometry, Color, DoubleSide, Float32BufferAttribute, Matrix4, Mesh,
  OrthographicCamera, Points, Raycaster, Scene, ShaderMaterial, Vector2,
  Vector3, WebGLRenderer,
} from 'three'
import {LineMaterial} from 'three/addons/lines/LineMaterial.js'
import {LineSegments2} from 'three/addons/lines/LineSegments2.js'
import {LineSegmentsGeometry} from 'three/addons/lines/LineSegmentsGeometry.js'
import {diff} from './camera.js'

const selection = '#e5198d'
const kinds = ['mesh', 'lines', 'points']

// 使用原有照明与颜色，避免切换框架后改变剖面观感。法向由屏幕导数确定。
function surfaceMaterial(hex, eye) {
  const rgb = new Color(hex).convertLinearToSRGB()
  return new ShaderMaterial({
    side: DoubleSide,
    uniforms: { tint: {value: rgb}, eye: {value: eye} },
    vertexShader: `
      varying vec3 pos;
      void main() {
        pos = position;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }`,
    fragmentShader: `
      varying vec3 pos;
      uniform vec3 tint;
      uniform vec3 eye;
      void main() {
        vec3 n = normalize(cross(dFdx(pos), dFdy(pos)));
        vec3 sun = normalize(vec3(.52, -.55, .84));
        float light = .58 + .25*max(dot(n,sun),0.) + .18*abs(dot(n,eye)) + .09*n.z;
        vec3 shade = tint*light + vec3(.035,.047,.064)
          + .06*pow(max(0.,dot(n,normalize(sun+eye))),16.);
        gl_FragColor = vec4(shade,1.);
      }`,
  })
}

function pointMaterial(hex, width, dpr) {
  return new ShaderMaterial({
    uniforms: {
      tint: {value: new Color(hex).convertLinearToSRGB()},
      width: {value: width}, dpr,
    },
    vertexShader: `
      uniform float width;
      uniform float dpr;
      void main() {
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.);
        gl_PointSize = dpr * width;
      }`,
    fragmentShader: `
      uniform vec3 tint;
      void main() {
        if (length(gl_PointCoord - .5) > .5) discard;
        gl_FragColor = vec4(tint,1.);
      }`,
  })
}

export function threeRenderer(canvas, cam, items) {
  const context = canvas.getContext('webgl2', {
    alpha: true, antialias: true, preserveDrawingBuffer: true,
  })
  if (!context) return null
  const renderer = new WebGLRenderer({canvas, context, alpha:true, antialias:true})
  renderer.autoClear = false
  renderer.setClearColor(0,0)
  const camera = new OrthographicCamera(-1,1,1,-1,0,2*cam.depth)
  const eye = new Vector3()
  const dpr = {value: 1}
  const ray = new Raycaster()
  const materials = new Map()
  // 点和线在实体之后单独绘制，共享同一相机。点击时反向检查这三个场景。
  const layers = kinds.map(kind => ({kind, scene: new Scene()}))
  const nodes = []
  let viewport = ''

  function material(kind, item, picked) {
    const hex = picked ? selection : item.color
    const width = (kind==='points' ? 10 : item.layer==='Rock bolts' ? 1.75 : 2.6) + (picked ? 3 : 0)
    const key = [kind, hex, width].join('/')
    if (!materials.has(key)) {
      const result = kind==='mesh' ? surfaceMaterial(hex, eye)
        : kind==='points' ? pointMaterial(hex, width, dpr)
        : new LineMaterial({color:hex, linewidth:width, worldUnits:false})
      materials.set(key, result)
    }
    return materials.get(key)
  }

  function add(layer, item) {
    const {kind, scene} = layer
    const [start, count] = item[kind]
    // 以同一场景原点消减大坐标，先用双精度相减再转 Float32，原坐标保持不变。
    const positions = new Float32Array(count*3)
    for (let i = 0; i < positions.length; i++) {
      positions[i] = item.coords[start*3+i] - cam.origin[i%3]
    }
    const normal = material(kind, item, false)
    let node
    if (kind === 'lines') {
      const geometry = new LineSegmentsGeometry().setPositions(positions)
      node = new LineSegments2(geometry, normal)
    } else {
      const geometry = new BufferGeometry()
      geometry.setAttribute('position', new Float32BufferAttribute(positions,3))
      node = kind==='mesh' ? new Mesh(geometry,normal) : new Points(geometry,normal)
    }
    node.userData.item = item
    scene.add(node)
    nodes.push({node, item, normal, highlighted: material(kind, item, true)})
  }

  function syncCamera() {
    const scale = Math.min(window.devicePixelRatio || 1, 2)
    const size = [cam.w, cam.h, scale].join('/')
    if (size !== viewport) {
      viewport = size
      dpr.value = scale
      renderer.setPixelRatio(scale)
      renderer.setSize(cam.w, cam.h, false)
    }
    const a = cam.halfWidth, b = a*cam.h/cam.w
    Object.assign(camera,{left:-a, right:a, top:b, bottom:-b})
    const [x,y,z] = cam.axes().map(axis => new Vector3(...axis))
    eye.copy(z)
    camera.position.fromArray(diff(cam.center,cam.origin)).addScaledVector(z,cam.depth)
    camera.quaternion.setFromRotationMatrix(new Matrix4().makeBasis(x,y,z))
    camera.updateProjectionMatrix()
    camera.updateMatrixWorld()
  }

  function paint(map) {
    for (const obj of nodes) {
      obj.field=null
      if(!map)continue
      const values=map.get(obj.item)
      if(!values)continue
      const lines=!!obj.item.lines, key=lines?'field-lines':'field-mesh'
      if(!materials.has(key))materials.set(key,fieldMaterial(lines))
      setScalars(obj.node.geometry,lines,values)
      obj.field=materials.get(key)
    }
  }

  function draw(visible, selected) {
    const active = new Set(visible)
    for (const {node,item,normal,highlighted,field} of nodes) {
      node.visible = active.has(item)
      node.material = item === selected ? highlighted : (field||normal)
    }
    syncCamera()
    renderer.clear()
    for (const layer of layers) {
      if (!layer.scene.children.length) continue
      renderer.clearDepth()
      renderer.render(layer.scene,camera)
    }
  }

  function pick(x,y,visible) {
    syncCamera()
    ray.setFromCamera(new Vector2(x*2/cam.w-1,1-y*2/cam.h),camera)
    ray.params.Points.threshold = cam.pixel*6
    ray.params.Line2 = {threshold:5}
    const active = new Set(visible)
    for (let i = layers.length - 1; i >= 0; i--) {
      const targets = layers[i].scene.children.filter(n => active.has(n.userData.item))
      const [hit] = ray.intersectObjects(targets,false)
      if (hit) {
        const item=hit.object.userData.item
        return item.indices?{...item,picked:item.indices[hit.faceIndex]}:item
      }
    }
    return null
  }

  function dispose() {
    for (const {node} of nodes) node.geometry.dispose()
    for (const m of materials.values()) m.dispose()
    for (const {scene} of layers) scene.clear()
    materials.clear()
    nodes.length = 0
    renderer.dispose()
    renderer.forceContextLoss()
  }

  try {
    for (const layer of layers) for (const item of items) if (item[layer.kind]) add(layer,item)
  } catch (error) {
    dispose()
    throw error
  }
  return {draw,pick,dispose,paint}
}
