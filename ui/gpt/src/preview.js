const seedChain = (id,name,mode,tasks,next_run,extra={}) => ({id,name,kind:'normal',enabled:true,rev:1,schedule:{mode,times:mode==='daily'?['08:30']:[],every_hours:mode==='interval'?2:0,at:mode==='once'?next_run:null},next_run,preamble:'',tasks:tasks.map(([title,nodes],i)=>({id:id+'-t'+i,name:title,enabled:true,retry:0,preamble:'',nodes:nodes.map((n,j)=>({id:id+'-n'+i+'-'+j,name:n,enabled:true,expose:j===0,code:'log.info('+JSON.stringify(n)+')',next:null,on_error:null,on_fail:'next',max_visits:100}))})),...extra});
const now = () => Date.now()/1000;
const localISO = ms => {const d=new Date(ms);return new Date(ms-d.getTimezoneOffset()*60000).toISOString().slice(0,19);};
const seed = () => {
  const at = m => localISO(Date.now()+m*60000);
  return [
    seedChain('daily-sync','晨间数据同步','daily',[['检查数据源',['检查连接','确认数据范围']],['同步与校验',['拉取增量','校验结果']]],at(35)),
    seedChain('archive','项目归档备份','interval',[['归档文件',['扫描变更','压缩归档']],['备份校验',['校验完整性']]],at(92)),
    seedChain('health','服务健康巡检','interval',[['服务状态',['获取状态','汇总结果']]],at(120)),
    seedChain('report','报表导出','manual',[['生成日报',['读入数据','生成报表','导出文件']]],null),
    seedChain('cache','缓存整理','manual',[['清理缓存',['统计空间','整理缓存']]],null,{enabled:false}),
    seedChain('snapshot','一次性快照','once',[['保存快照',['创建快照']]],at(184),{kind:'temp'})
  ];
};
const clone = value => value == null ? value : JSON.parse(JSON.stringify(value));
function err(code,message){return Object.assign(new Error(message),{code});}

/** Deliberately a simulation: never evaluates code or connects to the daemon. */
export function previewTransport({persistent=true,seedActivity=true}={}) {
  const storageKey='aris-preview-v1';
  const load=()=>{try{const value=persistent&&JSON.parse(localStorage.getItem(storageKey)||'null');return Array.isArray(value)?value:seed();}catch{return seed();}};
  let chains=load(), running=new Map(), listener=()=>{}, logs=[], history=[];
  const persist=()=>{if(persistent){try{localStorage.setItem(storageKey,JSON.stringify(chains));}catch{/* file origin may not expose storage */}}};
  const send=(event,data)=>listener({event,data});
  function addLog(chain,msg,level='info',run_id=null,ts=now()) {const value={ts,level,msg,chain_id:chain?.id||null,task_id:null,node_id:null,run_id};logs.push(value);if(logs.length>2000)logs.shift();send('log',value);}
  function result(chain,handle,status,finished=now()) {
    history.unshift({...handle,finished,status,error:status==='failed'?'演示：输出文件已被占用。':''});
    if(history.length>200)history.length=200;
  }
  const get=key=>{const chain=chains.find(c=>c.id===key);if(!chain)throw err('chain_not_found','任务链不存在。');return chain;};
  const scheduled=chain=>chain.schedule.mode==='once'?chain.schedule.at:chain.schedule.mode==='daily'||chain.schedule.mode==='interval'?localISO(Date.now()+3600000):null;
  let counter=0;
  const uid=()=>globalThis.crypto?.randomUUID?.()||('demo-'+Date.now().toString(36)+'-'+(++counter));
  function start(chain,args,delay=4800) {
    if(running.has(chain.id))throw err('already_running','任务链正在运行。');
    const task=chain.tasks.find(t=>t.id===args.task)||chain.tasks[0];
    const node=task?.nodes.find(n=>n.id===args.node)||task?.nodes[0];
    const handle={chain_id:chain.id,chain_name:chain.name,run_id:uid(),started:now(),trigger:args.trigger||'gui'};
    const progress={task_name:task?.name,node_name:node?.name,state:'running',detail:'正在模拟该节点'};
    const finish=(status)=>{const active=running.get(chain.id);if(!active)return;clearTimeout(active.timer);running.delete(chain.id);result(chain,handle,status);addLog(chain,status==='stopped'?'已停止模拟运行':'模拟运行完成',status==='stopped'?'warn':'info',handle.run_id);send('run',{...handle,state:'finished',status});
      if(status==='ok'&&chain.kind==='temp'&&chains.includes(chain)){chains=chains.filter(c=>c!==chain);persist();send('chains_changed',{reason:'delete',chain_id:chain.id});}
    };
    running.set(chain.id,{handle,progress,finish,timer:setTimeout(()=>finish('ok'),delay)});
    addLog(chain,'已受理模拟运行：'+chain.name,'info',handle.run_id);send('run',{...handle,state:'started'});return handle;
  }
  if(seedActivity){
    const ts=now();
    for(const [id,mins,seconds,status,trigger] of [['archive',18,11,'ok','schedule'],['report',47,4,'failed','gui'],['daily-sync',88,8,'ok','schedule'],['health',114,2,'ok','schedule']]){
      const c=chains.find(x=>x.id===id);if(!c)continue;
      result(c,{chain_id:id,chain_name:c.name,run_id:uid(),started:ts-mins*60-seconds,trigger},status,ts-mins*60);
      addLog(c,'开始：'+c.name,'info',history[0].run_id,ts-mins*60-seconds);
      addLog(c,status==='ok'?'演示运行完成':'演示：输出文件已被占用',status==='ok'?'info':'error',history[0].run_id,ts-mins*60);
    }
    history.sort((a,b)=>b.finished-a.finished);logs.sort((a,b)=>a.ts-b.ts);
    const active=chains.find(c=>c.id==='health');if(active){start(active,{trigger:'schedule'},72000);}
  }
  function request(cmd,args={}) {
    if(cmd==='ping')return {app:'Aris',version:'2.0.0',proto:1};
    if(cmd==='list_chains')return chains.filter(c=>!args.kind||args.kind===c.kind).map(c=>({...c,tasks:undefined,preamble:undefined,task_count:c.tasks.length,node_count:c.tasks.reduce((a,t)=>a+t.nodes.length,0),running:running.has(c.id)}));
    if(cmd==='get_chain'){const c=get(args.key);return {...c,running:running.get(c.id)?.handle||null};}
    if(cmd==='get_status'){if(args.key){get(args.key);const r=running.get(args.key);return {running:r?.handle||null,progress:r?.progress||null};}return {running:[...running.values()].map(r=>r.handle),running_count:running.size,chain_count:chains.length,max_parallel:4};}
    if(cmd==='get_history')return history.filter(h=>!args.key||h.chain_id===args.key).slice(0,args.limit||50);
    if(cmd==='tail_log')return logs.slice(-(args.n||200));
    if(cmd==='run_chain')return start(get(args.key),args);
    if(cmd==='stop_chain'){const r=running.get(get(args.key).id);if(r){clearTimeout(r.timer);r.timer=setTimeout(()=>r.finish('stopped'),650);}return {stopped:!!r};}
    if(cmd==='validate_chain')return {ok:true,errors:[],warnings:[{where:'离线预览',message:'未运行 Python 或结构校验；正式桌面版会使用后端校验。'}]};
    if(cmd==='check_code')return {ok:true,error:null,simulated:true};
    if(cmd==='create_chain'||cmd==='update_chain'){
      const next=clone(args.chain), existing=cmd==='update_chain'?get(next.id):null;
      if(existing&&existing.rev!==args.expected_rev)throw err('conflict','任务链已变化，请先重新读取。');
      next.id ||= uid();next.rev=(existing?.rev||0)+1;delete next.running;
      for(const task of next.tasks){task.id ||= uid();for(const node of task.nodes)node.id ||= uid();}
      if(!existing||JSON.stringify(existing.schedule)!==JSON.stringify(next.schedule))next.next_run=scheduled(next);
      next.updated_at=localISO(Date.now());chains=existing?chains.map(c=>c===existing?next:c):[...chains,next];persist();send('chains_changed',{reason:existing?'update':'create',chain_id:next.id,rev:next.rev});
      return {chain:next,validation:{ok:true,errors:[],warnings:[]},running:running.get(next.id)?.handle||null};
    }
    if(cmd==='delete_chain'){get(args.key);chains=chains.filter(c=>c.id!==args.key);persist();send('chains_changed',{reason:'delete',chain_id:args.key});return {deleted:true};}
    throw err('unknown_command','离线模式不支持此命令。');
  }
  return {demo:true,async request(cmd,args){return clone(request(cmd,args));},async subscribe(onEvent,onConnection){listener=onEvent;onConnection(true);},reset(){for(const r of running.values())clearTimeout(r.timer);chains=seed();running.clear();logs=[];history=[];persist();send('chains_changed',{reason:'rescan',changed:chains.map(c=>c.id)});}};
}
