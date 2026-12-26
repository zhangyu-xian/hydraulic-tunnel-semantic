import {test} from 'node:test'
import assert from 'node:assert/strict'
import {surface} from '../features/mesh/surface.js'
import {project} from '../features/rdf/layout.js'

test('Shared tetrahedron face is restored on set isolation',()=>{
  const nodes=[[0,0,0],[1,0,0],[0,1,0],[0,0,1],[0,0,-1]].map((p,i)=>['',i+1,...p])
  const cells=[['',81,'C3D4','tet',0,1,2,3],['',302,'C3D4','tet',1,0,2,4]]
  const data={cells,nodes,types:{C3D4:2}}
  const [item]=surface(data,[0,1])
  assert.deepEqual(item.mesh,[0,18])
  assert.equal(item.indices.length,6)
  assert.deepEqual(item.box,[[0,0,-1],[1,1,1]])
  const [single]=surface(data,[1])
  assert.deepEqual(single.mesh,[0,12])
  assert.deepEqual(single.indices,[1,1,1,1])
})
test('Line preview excludes orientation node and retains quadratic segments',()=>{
  const nodes=[[0,0,0],[1,0,0],[0,3,0]].map((p,i)=>['',i+1,...p])
  const cells=[['',82,'B31','line',0,1,2],['',5,'T3D3','line',0,2,1]]
  const [a,b]=surface({cells,nodes,types:{B31:1,T3D3:1}},[0,1])
  assert.deepEqual(a.coords,[0,0,0,1,0,0])
  assert.deepEqual(b.indices,[1,1])
  assert.equal(b.coords.length,12)
})
test('Link projection retains ELSET name and the mesh revision',()=>{
  const result=project([{file:'link',iri:'rel',source:{key:'a',global_id:'guid'},target:{key:'b',mesh_id:'rev-2',element_set:'Rod-42'}}])
  assert.equal(result.nodes[1].element_set,'Rod-42')
  assert.equal(result.nodes[1].mesh_id,'rev-2')
  assert.equal(result.nodes[1].guid,'')
  assert.equal(result.edges[0].target,'b')
})
