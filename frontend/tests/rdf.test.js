import test from 'node:test'
import assert from 'node:assert/strict'
import {clip,combine,positions,project} from '../features/rdf/layout.js'
import {openGraph} from '../features/rdf/api.js'

const e={file:'one',source:'a',target:'b',predicate:'urn:name',graph:''}
const first={nodes:[{key:'a'},{key:'b'}],edges:[e],focus:'a'}
test('Expansion deduplicates by statement and source without losing file provenance',()=>{
  const more={nodes:[{key:'a'},{key:'c'}],edges:[e,{...e,target:'c'},{...e,file:'two'}]}
  const result=combine(first,more)
  assert.equal(result.nodes.length,3)
  assert.equal(result.edges.length,3)
  for(const layout of ['layered','radial'])assert.equal(positions(result,layout).size,3)
})
test('A displayed link retains its raw node and both endpoint keys',()=>{
  const pair={key:'link',iri:'urn:a',source:{key:'s'},target:{key:'t'},type:'ls:DirectedBinaryLink',name:'L-0001'}
  const data=project([pair])
  assert.equal(data.edges[0].source,'s')
  assert.equal(data.edges[0].target,'t')
  assert.equal(data.edges[0].raw,'link')
  assert.equal(positions(data,'links').size,2)
  assert.equal(data.nodes[0].raw,pair.key)
})
test('Opening a selection preserves the order of the requested graphs',()=>{
  assert.deepEqual(openGraph([{id:'a'},{id:'b'}]).graphs,['a','b'])
  assert.equal(clip('A very long name',6),'A ver…')
})
test('Two consecutive linksets share a single middle endpoint in either order',()=>{
  const a={key:'A'},b={key:'B'},c={key:'C'}
  const edges=[{source:a,target:b,key:'one'},{source:b,target:c,key:'two'}]
  for(const rows of [edges,edges.slice().reverse()]){
    const data=project(rows)
    const p=positions(data,'links')
    assert.equal(data.nodes.length,3)
    assert.equal(data.nodes.find(n=>n.key==='B').kind,'shared')
    assert.ok(p.get('A').x<p.get('B').x&&p.get('B').x<p.get('C').x)
  }
})
