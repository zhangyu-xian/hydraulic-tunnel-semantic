import test from 'node:test'
import assert from 'node:assert/strict'
import {loadProject,portable,payload,fresh,isSource,resolve} from '../features/conversion/project.js'

const a={id:'a',name:'export.ifc',format:'IFC',schema:'IFC4X3_ADD2'}
const b={id:'b',name:'input.json',format:'JSON',role:'geometry_json'}
const config={input_ifc:'models/export.ifc',output_ifc:'output/out.ifc',geometry_json:'inputs\\input.json',
  structural_axis:{mode:'require',by_global_id:{member:[1,0,0]}},source_sha256:'a'.repeat(64),
  relationships:[{entity:'IfcRelNests',attributes:{},_注释:{input:'note'}}],_注释:{example:'说明'}}

test('Workspace IDs stay local, references and notes survive a portable project round trip',()=>{
  const form=loadProject(config,[a,b],'project.json')
  const task=payload(form,[a,b])
  assert.deepEqual(task.inputs,{input_ifc:'a',geometry_json:'b'})
  assert.equal(task.output_ifc,'out.ifc')
  assert.deepEqual(task.settings.structural_axis,config.structural_axis)
  const copy=portable(form,[a,b])
  assert.equal(copy.geometry_json,b.name)
  assert.deepEqual(copy._注释,config._注释)
  assert.deepEqual(copy.relationships,config.relationships)
  assert.deepEqual(payload(loadProject(copy,[a,b],'again'),[a,b]),task)
})
test('Ambiguous names and mismatched sidecars are never silently selected',()=>{
  const d=loadProject(config,[a,{...a,id:'other'},{...b,role:'audit_json'}],'project.json')
  assert.deepEqual(d.refs,{})
  assert.throws(()=>payload(d,[a,b]),/Resolve/)
  assert.equal(resolve(d,[a,b]).refs.geometry_json,'b')
  assert.equal(isSource({...a,schema:'IFC4X4'}),false)
})
test('No inferred transform or axis, no schema path and no disabled validation',()=>{
  const d=fresh(a)
  assert.equal(payload(d,[a]).settings.curve_transform_mm,null)
  assert.deepEqual(payload(d,[a]).settings.structural_axis,{mode:'require'})
  assert.throws(()=>payload({...d,axis:'confirmed',direction:'0,0,0'},[a]),/non-zero/)
  assert.throws(()=>payload({...d,extra:'{"express":"outside.exp"}'},[a]),/dedicated/)
  assert.throws(()=>loadProject({...config,run_express_rules:false},[],'bad'),/validation/)
  assert.throws(()=>payload({...d,output:'EXPORT.ifc'},[a]),/differ/)
})
