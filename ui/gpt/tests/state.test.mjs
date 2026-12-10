import test from 'node:test';
import assert from 'node:assert/strict';
import {appendSnapshot,mergeDraft,virtualWindow} from '../src/state-utils.js';
import {previewTransport} from '../src/preview.js';
import {createTransport} from '../src/transport.js';

test('merges independent edits and keeps unknown fields and fresh metadata',()=>{
  const base={id:'c',rev:1,name:'旧名',next_run:'旧时间',tasks:[{id:'t',nodes:[{id:'n',code:'old',unknown:1}]}]};
  const draft=structuredClone(base);draft.tasks[0].nodes[0].code='new';
  const latest=structuredClone(base);latest.rev=2;latest.next_run='新时间';latest.tasks[0].nodes[0].unknown=2;
  assert.deepEqual(mergeDraft(base,draft,latest),{chain:{...latest,tasks:[{id:'t',nodes:[{id:'n',code:'new',unknown:2}]}]},conflicts:[]});
});
test('flags overlapping changes rather than silently saving an old draft',()=>{
  const base={name:'old',tasks:[{id:'t',name:'old'}]};
  const local={name:'local',tasks:[{id:'t',name:'local'}]};
  const remote={name:'remote',tasks:[{id:'t',name:'remote'}]};
  assert.deepEqual(mergeDraft(base,local,remote).conflicts,['name','tasks[t].name']);
});
test('retains bounded rows and only suppresses overlap with stream events',()=>{
  const row={ts:100,level:'info',msg:'foo'};const tail={ts:101,level:'info',msg:'bar'};
  assert.deepEqual(appendSnapshot([row,row],[row,tail]),[row,row,tail]);
  assert.deepEqual(virtualWindow(2000,32000,320),{start:993,end:1017,size:64000});
  assert.deepEqual(virtualWindow(7,0,320),{start:0,end:7,size:224});
});
test('native integration uses invoke and retains backend error codes',async()=>{
  const api={core:{invoke:async(name,params)=>{assert.equal(name,'aris_request');assert.equal(params.cmd,'update_chain');throw {code:'write_disabled',message:'后端只读'};}},event:{listen:async()=>{}}};
  const ipc=createTransport(api);
  await assert.rejects(ipc.request('update_chain',{chain:{}}),{code:'write_disabled',message:'后端只读'});
});
test('preview edits, optimistic conflicts, and simulated stop without real execution',async()=>{
  const ipc=previewTransport({persistent:false,seedActivity:false}), events=[];
  await ipc.subscribe(e=>events.push(e),connected=>assert.equal(connected,true));
  const original=(await ipc.request('list_chains'))[0];
  const chain=await ipc.request('get_chain',{key:original.id});
  chain.name='改名';chain.user_extension={value:42};
  const saved=await ipc.request('update_chain',{chain,expected_rev:chain.rev});
  assert.equal(saved.chain.user_extension.value,42);
  await assert.rejects(ipc.request('update_chain',{chain,expected_rev:chain.rev}),{code:'conflict'});
  assert.equal((await ipc.request('check_code',{code:'invalid'})).simulated,true);
  await ipc.request('run_chain',{key:chain.id});await ipc.request('stop_chain',{key:chain.id});
  assert.equal((await ipc.request('get_status')).running_count,1);
  await new Promise(resolve=>setTimeout(resolve,700));
  assert.equal((await ipc.request('get_status')).running_count,0);
  assert.equal((await ipc.request('get_history'))[0].status,'stopped');
  assert.ok(events.some(e=>e.event==='chains_changed'));
});
