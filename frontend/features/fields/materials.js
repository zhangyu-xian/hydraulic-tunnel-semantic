import {DoubleSide,ShaderMaterial,Float32BufferAttribute} from 'three'
import {LineMaterial} from 'three/addons/lines/LineMaterial.js'
import {rampGLSL} from './contours.js'

// 结果色不参与光照，避免将阴影误判为数值变化。普通网格材质仍使用原有光照。
export function fieldMaterial(lines){
  if(!lines)return new ShaderMaterial({
    side:DoubleSide,
    vertexShader:'attribute float sampleValue; varying float t; void main(){t=sampleValue;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
    fragmentShader:'varying float t;'+rampGLSL+'void main(){gl_FragColor=vec4(fieldColor(t),1.);}'
  })
  // 沿粗线插值标量，保留 Three.js 的端部和拾取算法。
  const mat=new LineMaterial({color:0xffffff,linewidth:4.5,worldUnits:false,vertexColors:true})
  mat.fragmentShader=rampGLSL+mat.fragmentShader.replace('#include <color_fragment>','diffuseColor.rgb = sRGBTransferEOTF(vec4(fieldColor(vColor.r), 1.)).rgb;')
  return mat
}

export function setScalars(geometry,lines,values){
  if(!lines){
    const prev=geometry.getAttribute('sampleValue')
    if(!prev)geometry.setAttribute('sampleValue',new Float32BufferAttribute(values,1))
    else {prev.array.set(values);prev.needsUpdate=true}
  }else{
    const prev=geometry.getAttribute('instanceColorStart')
    const array=prev?prev.data.array:new Float32Array(values.length*3)
    for(let i=0;i<values.length;i++)array[i*3]=values[i]
    if(prev)prev.data.needsUpdate=true
    else geometry.setColors(array)
  }
}
