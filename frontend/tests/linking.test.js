import test from 'node:test'
import assert from 'node:assert/strict'
import {binding,matches} from '../features/linking/model.js'

const plan={
  linkset:{from_document:'detail',to_document:'analysis'},
  documents:{detail:{filename:'a.ifc',sha256:'AA'},analysis:{filename:'b.ifc'}}
}
const info={plan,files:[
  {name:'a.ifc',id:'wrong',sha256:'bb'},
  {name:'renamed.ifc',id:'right',sha256:'aa'},
  {name:'b.ifc',id:'analysis',sha256:'cc'}]}

test('A digest takes priority over a display name',()=>{
  assert.equal(binding(info,{from:'wrong'},'from').valid,false)
  assert.equal(binding(info,{from:'right'},'from').valid,true)
  assert.equal(binding(info,{from:''},'from').valid,false)
})
test('A rule without a digest uses the exact file name and shows a warning',()=>{
  assert.equal(binding(info,{to:'right'},'to').valid,false)
  assert.equal(binding(info,{to:'analysis'},'to').valid,true)
  assert.match(binding(info,{to:'analysis'},'to').note,/no hash/)
})
test('Search both IFC endpoints and flagged groups without guessing missing names',()=>{
  const source={step:101,name:'COMPONENT-A',global_id:'source-key'}
  const target={step:202,name:null,global_id:'target-key'}
  const row={source,target,rule_ids:['RULE-01'],values:{'RULE-01':'COMPONENT-A'}}
  for(const term of ['component-a','RULE-01','target-key','source-key','#101','#202'])assert.equal(matches(row,term),true)
  assert.equal(matches(row,'COMPONENT-B'),false)
  assert.equal(matches({rule_id:'R-02',source:[source,target],target:[],reason:'ambiguous'},'#202'),true)
})
