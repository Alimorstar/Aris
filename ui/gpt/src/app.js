import {createTransport} from './transport.js';
import {makeEditor,emptyChain} from './editor.js';
import {pages,overview,chainsPage,historyPage,logsPage,settings,chainItems,chainDetail,chainName} from './pages.js';
import {badge,blank,esc,icon,time} from './view-kit.js';
import {appendSnapshot,LOG_LIMIT,mergeDraft,virtualWindow} from './state-utils.js';
import './theme.css';
import './editor.css';

const $=id=>document.getElementById(id), view=$('view');
const ipc=createTransport();
const s={page:'overview',theme:document.documentElement.dataset.theme==='night'?'night':'day',demo:ipc.demo,connected:false,readOnly:false,chains:[],history:[],logs:[],running:new Map(),stopping:new Map(),fetchingRun:new Set(),selected:'',detail:null,progress:null,search:'',kind:'all',historyChain:'',historyResult:'',logChain:'',logLevel:'',logSearch:'',logRun:'',follow:true};
const preference=s.demo?'aris-preview-theme-'+s.theme:'aris-desktop-theme';
try{const t=localStorage.getItem(preference);if(['day','night'].includes(t))s.theme=t;}catch{/* file URI storage may be unavailable */}
let disposeEditor=null, editing=null, dirty=false, refreshTimer, refreshWork, refreshAgain=false, notices, detailSeq=0, pulse, logTask, logsSnapshot=null, virtualRows=[], logScroll=0, dialogPending=false, editorMark, resyncLogs=true;
for(const el of document.querySelectorAll('[data-icon]'))el.innerHTML=icon(el.dataset.icon);

function notify(text){const toast=$('notice');toast.textContent=text;toast.hidden=false;clearTimeout(notices);notices=setTimeout(()=>toast.hidden=true,4200);}
function theme(value){
  s.theme=value;document.documentElement.dataset.theme=value;
  try{localStorage.setItem(preference,value);}catch{/* offline Safari may disable localStorage */}
  const next=value==='night'?'日间':'深色';$('theme-toggle').innerHTML=icon(value==='night'?'sun':'moon');$('theme-toggle').title='切换到'+next;$('theme-toggle').setAttribute('aria-label','切换到'+next);
  if(s.page==='settings')render();
}
function syncChrome(){
  $('crumb').textContent=pages[s.page];$('chain-count').textContent=s.connected?String(s.chains.length):'';
  const state=s.demo?'离线预览':s.connected?'后端已连接':'后端未连接';
  $('environment').textContent=s.demo?'演示数据':s.readOnly?'只读模式':'本地工作台';
  $('connection-state').textContent=state;$('connection-caption').textContent=s.demo?'操作不会影响真实任务':s.connected?'仅连接本机后端':'请独立启动 Aris';
  $('connection-dot').dataset.state=s.demo?'demo':s.connected?'connected':'offline';
  for(const nav of document.querySelectorAll('.nav-btn[data-page]')){if(nav.dataset.page===(s.page==='editor'?'chains':s.page))nav.setAttribute('aria-current','page');else nav.removeAttribute('aria-current');}
}
function render(){
  syncChrome();if(s.page==='editor')return;
  const focused=view.contains(document.activeElement)?document.activeElement:null;
  const focusId=focused?.id, selection=focusId&&focused instanceof HTMLInputElement?[focused.selectionStart,focused.selectionEnd]:null;
  const focusAction=focused?.dataset.action, focusData=focused?.dataset.id;
  const focusLog=focused?.dataset.index;
  const oldLog=$('log-window');if(oldLog&&!s.follow)logScroll=oldLog.scrollTop;
  view.innerHTML=({overview,chains:chainsPage,history:historyPage,logs:logsPage,settings})[s.page](s);
  if(s.page==='logs'){
    $('log-window').addEventListener('scroll',scheduleVirtual,{passive:true});updateLogs();
    if(!s.follow)$('log-window').scrollTop=logScroll;
    paintRows();
  }
  if(focusId||focusAction){const target=(focusId&&$(focusId))||[...view.querySelectorAll('[data-action]')].find(el=>el.dataset.action===focusAction&&el.dataset.id===focusData&&el.dataset.index===focusLog);
    if(target){target.focus({preventScroll:true});if(selection&&selection[0]!=null)target.setSelectionRange(...selection);}}
}
function closeMenu(){ $('sidebar').dataset.open='false';$('menu-toggle').setAttribute('aria-expanded','false'); }
function confirmAction(title,text,label='确认',danger=false,fields=null){
  if(dialogPending)return Promise.resolve(false);
  const dialog=$('dialog');dialogPending=true;
  $('dialog-title').textContent=title;$('dialog-body').textContent=text;$('dialog-fields').replaceChildren(...(fields?[fields]:[]));
  const button=$('dialog-confirm');button.textContent=label;button.className='btn '+(danger?'btn-danger':'btn-primary');dialog.returnValue='cancel';dialog.showModal();
  return new Promise(resolve=>dialog.addEventListener('close',()=>{dialogPending=false;resolve(dialog.returnValue==='confirm');},{once:true}));
}
async function go(page){
  if(!pages[page]||page==='editor')return false;
  if(editing?.saving&&dirty){notify('正在保存，请稍候。');return false;}
  if(s.page==='editor'&&dirty&&!await confirmAction('放弃本次修改？','尚未保存的修改不会写入任务链。','放弃修改',true))return false;
  leaveEditor();s.page=page;closeMenu();render();window.scrollTo(0,0);$('workspace').focus({preventScroll:true});
  if(page==='chains'&&s.selected)void loadDetail();return true;
}
function leaveEditor(){if(disposeEditor)disposeEditor();disposeEditor=null;editing=null;dirty=false;}
function showError(error,{quiet=false}={}){
  if(error.code==='write_disabled'){s.readOnly=true;syncChrome();if(s.page==='editor'&&editorMark){editorMark.textContent='后端只读：已保留当前草稿，无法保存。';editorMark.hidden=false;for(const btn of view.querySelectorAll('[data-write]'))btn.disabled=true;}}
  if(error.code==='offline'||error.code==='protocol')setConnection(false,error.message);
  if(!quiet)notify(error.message||'操作失败。');
  if(s.page!=='editor')render();
}
function setConnection(next,message){
  if(s.demo)next=true;
  const changed=s.connected!==next||!!(message&&s.connectionMessage!==message);
  s.connected=next;s.connectionMessage=next?'':message||s.connectionMessage;
  if(!next){s.readOnly=false;if(s.page==='editor'&&editorMark){editorMark.textContent='与后端断开连接，当前草稿已保留在此窗口。';editorMark.hidden=false;}}
  if(changed)render();
}
function queueRefresh(ms=210){clearTimeout(refreshTimer);refreshTimer=setTimeout(()=>void refresh(false),ms);}
async function refresh(manual=false){
  if(refreshWork){refreshAgain=true;return refreshWork;}
  refreshWork=(async()=>{
    const first=!s.connected, sync=first||resyncLogs, buffer=[];logsSnapshot=buffer;resyncLogs=false;
    try{
      const jobs=[ipc.request('list_chains'),ipc.request('get_status'),ipc.request('get_history',{limit:200})];
      if(sync||manual||s.demo)jobs.push(ipc.request('tail_log',{n:300}));else jobs.push(Promise.resolve(null));
      const [chains,status,history,logs]=await Promise.all(jobs);
      s.chains=chains;s.history=history;s.running=new Map(status.running.map(j=>[j.chain_id,j]));s.parallel=status.max_parallel;
      for(const [id,run] of s.stopping)if(!s.running.has(id)||(run&&s.running.get(id)?.run_id!==run))s.stopping.delete(id);
      if(logs){const keep=sync||s.demo||!logs.length?[]:s.logs.filter(row=>row.ts<logs[0].ts);s.logs=[...keep,...appendSnapshot(logs,buffer)].slice(-LOG_LIMIT);}
      setConnection(true);
      if(!s.chains.some(c=>c.id===s.selected)){s.selected=s.chains[0]?.id||'';s.detail=null;s.progress=null;s.detailError='';}
      if(s.page==='chains'&&s.selected)void loadDetail();
      if(first&&editing&&!editing.fresh)void markExternal(editing.chain.id);
      render();if(manual)notify(s.demo?'演示数据已刷新':'已连接，数据已刷新');
    }catch(e){if(sync)resyncLogs=true;showError(e,{quiet:!manual});}
    finally{logsSnapshot=null;}
  })();
  try{await refreshWork;}finally{refreshWork=null;if(refreshAgain){refreshAgain=false;queueRefresh(40);}}
}
async function loadDetail(){
  const seq=++detailSeq,id=s.selected;s.detailError='';
  try{
    const [chain,status]=await Promise.all([ipc.request('get_chain',{key:id}),ipc.request('get_status',{key:id})]);
    if(seq!==detailSeq||s.selected!==id)return;s.detail=chain;s.progress={id,value:status.progress};
  }catch(e){if(seq!==detailSeq||s.selected!==id)return;s.detailError=e.message;}
  if(s.page==='chains'&&s.selected===id){const box=$('chain-detail');if(box){const focused=box.contains(document.activeElement)?document.activeElement.dataset.action:null;box.innerHTML=chainDetail(s);if(focused)Array.from(box.querySelectorAll('[data-action]')).find(button=>button.dataset.action===focused)?.focus({preventScroll:true});}}
}
async function markExternal(id){
  const ctx=editing;if(!ctx||ctx.fresh||ctx.chain.id!==id)return;
  try{const latest=await ipc.request('get_chain',{key:id});if(editing!==ctx)return;
    if(JSON.stringify({...latest,running:null})!==JSON.stringify({...ctx.chain,running:null})){editorMark.textContent='检测到磁盘版本有更新。草稿未被覆盖，保存时会检查冲突。';editorMark.hidden=false;}
  }catch(e){if(editing===ctx){editorMark.textContent='无法读取磁盘上的当前版本：'+e.message+' 草稿未被覆盖。';editorMark.hidden=false;}}
}
function receive({event,data}){
  if(event==='log'){s.logs.push(data);if(s.logs.length>LOG_LIMIT)s.logs.shift();if(logsSnapshot){logsSnapshot.push(data);if(logsSnapshot.length>LOG_LIMIT)logsSnapshot.shift();}if(s.page==='logs')scheduleLogs();return;}
  if(event==='notice'){if(data.msg)notify(data.msg);return;}
  if(event==='status'){if(s.selected===data.chain_id){s.progress={id:data.chain_id,value:data};if(s.page==='chains'&&!$('chain-detail')?.contains(document.activeElement))$('chain-detail').innerHTML=chainDetail(s);}return;}
  if(event==='run'){queueRefresh(400);return;}
  if(event==='chains_changed'){
    const id=editing?.chain.id;if(id&&(data.chain_id===id||data.changed?.includes(id)))void markExternal(id);
    queueRefresh();
  }
}
function scheduleLogs(){if(logTask)return;logTask=requestAnimationFrame(()=>{logTask=0;if(s.page==='logs')updateLogs();});}
function updateLogs(){
  const windowEl=$('log-window'), canvas=$('log-canvas');if(!windowEl||!canvas)return;
  const query=s.logSearch.trim().toLowerCase();
  virtualRows=s.logs.filter(l=>(!s.logChain||l.chain_id===s.logChain)&&(!s.logLevel||l.level===s.logLevel||s.logLevel==='warn'&&l.level==='warning')&&(!s.logRun||l.run_id===s.logRun)&&(!query||String(l.msg).toLowerCase().includes(query)));
  canvas.style.height=virtualRows.length?virtualWindow(virtualRows.length,0,0).size+'px':'auto';
  if(s.follow)windowEl.scrollTop=windowEl.scrollHeight;
  $('log-meta').textContent='显示 '+virtualRows.length+' / '+s.logs.length+' 条'+(s.follow?' · 跟随最新':' · 跟随已暂停');
  paintRows();
}
function scheduleVirtual(){if(pulse)return;pulse=requestAnimationFrame(()=>{pulse=0;if(s.page==='logs')paintRows();});}
function paintRows(){
  const win=$('log-window'), canvas=$('log-canvas');if(!win||!canvas)return;
  if(!virtualRows.length){canvas.innerHTML=blank('没有符合条件的日志','修改筛选条件，或等待下一条输出。','terminal');return;}
  const {start,end}=virtualWindow(virtualRows.length,win.scrollTop,win.clientHeight);
  const active=canvas.contains(document.activeElement)?document.activeElement.dataset.index:null;
  canvas.innerHTML=virtualRows.slice(start,end).map((r,i)=>'<div class="log-row" role="listitem" aria-setsize="'+virtualRows.length+'" aria-posinset="'+(start+i+1)+'" style="top:'+((start+i)*32)+'px"><time>'+time(r.ts,true).split(' ').at(-1)+'</time>'+badge(r.level)+'<button class="text-btn message" type="button" title="显示完整日志" data-action="log-line" data-index="'+(start+i)+'">'+esc(r.msg)+'</button></div>').join('');
  if(active!=null)canvas.querySelector('[data-index="'+Number(active)+'"]')?.focus({preventScroll:true});
}

async function edit(key){
  try{
    const current=key?await ipc.request('get_chain',{key}):emptyChain();
    leaveEditor();s.page='editor';dirty=false;const ctx={chain:current,fresh:!key};editing=ctx;
    view.replaceChildren();editorMark=document.createElement('div');editorMark.className='banner warning';editorMark.hidden=true;editorMark.setAttribute('role','status');const host=document.createElement('div');view.append(editorMark,host);syncChrome();window.scrollTo(0,0);$('workspace').focus({preventScroll:true});
    disposeEditor=makeEditor({chain:current,host,fresh:!key,readOnly:s.readOnly,demo:s.demo,onDirty:v=>dirty=v,onCancel:()=>go('chains'),
       isReadOnly:()=>s.readOnly,onValidate:chain=>ipc.request('validate_chain',{chain}),onCheck:(code,kind,label)=>ipc.request('check_code',{code,kind,label}),
       onSave:async chain=>{ctx.saving=true;try{return await saveEdit(ctx,chain);}finally{ctx.saving=false;}},onDelete:()=>deleteEdit(ctx)});
  }catch(e){showError(e);}
}
async function saveEdit(ctx,chain){
  if(!s.connected)throw new Error('后端未连接。请先重试连接，草稿已保留。');
  if(s.readOnly)throw new Error('后端为只读模式，不能保存任务链。');
  const cmd=ctx.fresh?'create_chain':'update_chain';
  try{
    let result;
    if(ctx.fresh)result=await ipc.request(cmd,{chain});
    else {
      const latest=await ipc.request('get_chain',{key:ctx.chain.id});
      const merged=mergeDraft(ctx.chain,chain,latest);
      if(merged.conflicts.length)throw Object.assign(new Error('磁盘版本与当前草稿改了同一处；未覆盖。保留此窗口可查看草稿，可用另一个工作台查看最新版本。'),{code:'conflict',details:merged.conflicts.join('\n')});
      const changed=latest.rev!==ctx.chain.rev||JSON.stringify({...latest,running:null})!==JSON.stringify({...ctx.chain,running:null});
      if(changed&&!await confirmAction('使用最新版本保存？','磁盘版本有新改动。你的修改与它不重叠，可合并后保存。','合并并保存'))throw new Error('没有保存，草稿仍在。');
      if(editing!==ctx)return;
      result=await ipc.request(cmd,{chain:merged.chain,expected_rev:latest.rev});
    }
    if(editing===ctx){dirty=false;s.selected=result.chain.id;s.detail=result.chain;await go('chains');}
    const issues=(result.validation?.errors?.length||0)+(result.validation?.warnings?.length||0);
    notify(result.running?'已保存；运行中的版本不会改变。':issues?'已保存，校验有 '+issues+' 条提示。':'任务链已保存。');queueRefresh(0);
  }catch(e){if(e.code==='write_disabled'||e.code==='offline')showError(e,{quiet:true});if(e.code==='conflict'&&!e.details)e.message+=' 草稿已保留，请重新保存以比较最新版本。';throw e;}
}
async function deleteEdit(ctx){
  if(ctx!==editing||s.readOnly)return;
  if(!await confirmAction('删除任务链？',s.demo?'只会删除浏览器中的示例配置。':'「'+chainName(ctx.chain)+'」将送往回收站；正在进行的本次运行不受影响。','删除任务链',true))return;
  try{await ipc.request('delete_chain',{key:ctx.chain.id});if(editing===ctx){dirty=false;s.selected='';await go('chains');}notify('任务链已删除。');queueRefresh(0);}catch(e){showError(e);}
}
async function run(key,stop=false,where={}){
  if(s.fetchingRun.has(key)||!s.connected)return;
  if(stop&&!await confirmAction('请求停止运行？','Aris 会等待当前节点响应，不会马上中断。','请求停止',true))return;
  s.fetchingRun.add(key);render();
  try{
    if(stop){const response=await ipc.request('stop_chain',{key});if(response.stopped)s.stopping.set(key,s.running.get(key)?.run_id);notify(response.stopped?'已请求停止，等待节点响应。':'此任务链已不在运行。');}
    else {const result=await ipc.request('run_chain',{key,trigger:'gui',...where});s.running.set(key,result);notify(s.demo?'已开始模拟运行。':'运行请求已受理。');}
  }catch(e){showError(e);}finally{s.fetchingRun.delete(key);render();queueRefresh(100);}
}
async function runFrom(key){
  const c=s.detail;if(!c||c.id!==key)return;
  const wrap=document.createElement('div'),task=document.createElement('select'),node=document.createElement('select');
  function field(label,select){const l=document.createElement('label');l.className='select-line';select.setAttribute('aria-label',label);l.append(label,select);wrap.append(l);}
  function put(select,list,initial){select.replaceChildren(new Option(initial,''),...list.map(o=>new Option(o.name||o.id,o.id)));}
  const tasks=c.tasks.filter(t=>t.enabled!==false);put(task,tasks,'从任务链开头');put(node,[],'从任务开头');node.disabled=true;field('起始任务',task);field('起始节点（只列出已开放节点）',node);
  task.addEventListener('change',()=>{const selected=tasks.find(t=>t.id===task.value);put(node,(selected?.nodes||[]).filter(n=>n.expose&&n.enabled!==false),'从任务开头');node.disabled=!selected;});
  if(await confirmAction('从指定位置运行','选择任务与已开放的节点。','运行',false,wrap))await run(key,false,{...(task.value?{task:task.value}:{}),...(node.value?{node:node.value}:{})});
}

async function filterLogs(id='',run=''){s.logChain=id;s.logRun=run;s.logSearch='';s.logLevel='';if(s.page==='logs')render();else await go('logs');}
document.addEventListener('click',async event=>{
  const nav=event.target.closest('[data-page]');if(nav){await go(nav.dataset.page);return;}
  const button=event.target.closest('[data-action]');if(!button||button.disabled)return;const {action,id}=button.dataset;
  if(['chains','history'].includes(action)){await go(action);return;}
  if(action==='new'||action==='edit'){if(s.connected)await edit(action==='edit'?id:'');return;}
  if(action==='pick'){
    if(s.selected!==id){s.selected=id;s.detail=null;s.detailError='';s.progress=null;}
    if(s.page!=='chains')await go('chains');else{render();void loadDetail();}return;
  }
  if(action==='refresh'){void refresh(true);return;}
  if(action==='run'||action==='stop'){await run(id,action==='stop');return;}
  if(action==='run-from'){await runFrom(id);return;}
  if(action==='chain-logs'||action==='run-logs'){await filterLogs(id,button.dataset.run||'');return;}
  if(action==='follow'){if(s.follow)logScroll=$('log-window')?.scrollTop||0;s.follow=!s.follow;render();return;}
  if(action==='clear-log-run'){s.logRun='';render();return;}
  if(action==='log-line'){const row=virtualRows[Number(button.dataset.index)];if(row){const pre=document.createElement('pre');pre.className='log-full';pre.textContent=row.msg;await confirmAction('完整日志',time(row.ts,true),'关闭',false,pre);}return;}
  if(action==='theme'){theme(button.dataset.theme);return;}
  if(action==='reset'&&await confirmAction('恢复示例数据？','这会重置本浏览器中编辑过的离线示例。','恢复示例',true)){ipc.reset();notify('示例数据已恢复。');void refresh();}
});
view.addEventListener('input',event=>{
  const target=event.target;
  if(target.id==='chain-search'){s.search=target.value;$('chain-list').innerHTML=chainItems(s);}
  if(target.id==='log-search'){s.logSearch=target.value;updateLogs();}
});
view.addEventListener('change',event=>{
  const props={'chain-kind':'kind','history-chain':'historyChain','history-result':'historyResult','log-chain':'logChain','log-level':'logLevel'};
  const prop=props[event.target.id];if(prop){s[prop]=event.target.value;if(prop==='logChain')s.logRun='';render();}
});
$('theme-toggle').addEventListener('click',()=>theme(s.theme==='day'?'night':'day'));
$('top-refresh').addEventListener('click',()=>void refresh(true));
$('menu-toggle').addEventListener('click',()=>{const open=$('sidebar').dataset.open!=='true';$('sidebar').dataset.open=String(open);$('menu-toggle').setAttribute('aria-expanded',String(open));});
window.addEventListener('keydown',event=>{if(event.key==='Escape'&&$('sidebar').dataset.open==='true'){closeMenu();$('menu-toggle').focus();}});
window.addEventListener('beforeunload',event=>{if(dirty){event.preventDefault();event.returnValue='';}});
async function init(){
  theme(s.theme);render();
  try{await ipc.subscribe(receive,(connected,message)=>{if(connected){resyncLogs=true;void refresh();}else setConnection(false,message);});}catch(e){notify('事件订阅失败：'+e.message);}
  if(!s.connected&&!refreshWork)void refresh();
  if(!s.demo)setInterval(()=>{if(s.connected&&(s.running.size||s.stopping.size))void refresh();},5000);
}
void init();
