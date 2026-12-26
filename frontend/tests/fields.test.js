import {test} from 'node:test'
import assert from 'node:assert/strict'
import {normalized,range,connectivity,missing,color,stops} from '../features/fields/contours.js'
import {surface} from '../features/mesh/surface.js'

const mesh={nodes:[0,1,2,3].map(i=>['I',i+1,i,0,0]),cells:[['I',8,'B31','line',0,1,3],['I',11,'B31','line',1,2,3]],types:{B31:2}}
test('Nodal statistics use unique connected nodes and exclude beam orientation',()=>{
  const r=range(mesh,[1,0],true,[-4,0,3,99])
  assert.deepEqual([r.lo,r.hi,r.count,r.lowCell,r.highCell],[-4,3,3,0,1])
  assert.deepEqual(connectivity(['',1,'B32','line',3,6,4,8]),[3,6,4])
})
test('Stress samples are constant on one element and missing stays gray',()=>{
  const [item]=surface(mesh,[1,0])
  assert.deepEqual([...normalized(item,false,[7,NaN],{lo:7,hi:7})],[-1,-1,.5,.5])
  assert.deepEqual([...normalized(item,true,[0,3,6],{lo:0,hi:6})],[.5,1,0,.5])
  assert.deepEqual(color(-1),missing)
  assert.deepEqual(color(.5),stops[3])
  assert.deepEqual(color(1),stops[6])
})
test('Missing corner masks the triangle, complete faces interpolate by node',()=>{
  const item={indices:[7,7],nodeIds:[0,1,2,0,2,3]}
  assert.deepEqual([...normalized(item,true,[0,NaN,1,2],{lo:0,hi:2})],[-1,-1,-1,0,.5,1])
  const stat=range(mesh,[1],false,[45,NaN])
  assert.equal(stat.count,0)
  assert.equal(stat.total,1)
})
