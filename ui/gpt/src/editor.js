import {minimalSetup} from 'codemirror';
import {python} from '@codemirror/lang-python';
import {EditorView} from '@codemirror/view';
import {HighlightStyle,syntaxHighlighting} from '@codemirror/language';
import {tags} from '@lezer/highlight';

const pythonColors=syntaxHighlighting(HighlightStyle.define([
  {tag:tags.keyword,color:'var(--accent)',fontWeight:'700'},
  {tag:[tags.string,tags.special(tags.string)],color:'var(--success)'},
  {tag:[tags.number,tags.bool,tags.null],color:'var(--warning)'},
  {tag:tags.comment,color:'var(--muted)',fontStyle:'italic'},
  {tag:tags.invalid,color:'var(--danger)'}
]));
import {icon} from './view-kit.js';

export const emptyChain=()=>({id:'',name:'',kind:'normal',enabled:true,schedule:{mode:'manual',times:[],every_hours:0,at:null},preamble:'',next_run:null,tasks:[]});
const emptyTask=()=>({id:'',name:'',enabled:true,retry:0,preamble:'',nodes:[]});
const emptyNode=()=>({id:'',name:'',enabled:true,expose:false,code:'',next:null,on_error:null,on_fail:'next',max_visits:100});
const clone=x=>JSON.parse(JSON.stringify(x));
function el(tag, cls, text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!=null)n.textContent=text;return n;}
function button(name, fn, variant='', glyph=''){
  const b=el('button','btn '+variant);b.type='button';if(glyph)b.innerHTML=icon(glyph);b.append(el('span','',name));b.addEventListener('click',fn);return b;
}
function label(text,control){const shell=el('label','edit-field');shell.append(el('span','',text),control);return shell;}
function options(select, pairs, value){
  select.replaceChildren(...pairs.map(([id,title])=>{const o=el('option','',title);o.value=id;return o;}));select.value=value??'';
}

export function makeEditor({chain,host,onSave,onValidate,onCheck,onCancel,onDirty,onDelete,readOnly,isReadOnly=()=>readOnly,fresh,demo}) {
  const draft=clone(chain), doc=el('div','editor');let dead=false,busy=false,dirty=false;
  const cms=new Set(), scope=new Map(), locked=new Set();
  const mark=()=>{if(!dirty){dirty=true;onDirty(true);}};
  function lock(b){locked.add(b);return b;}
  function control(text,obj,key,{type='text',values=null,hint='',min,step,disabled=readOnly}={}){
    const i=el(values?'select':'input','field-input');i.disabled=disabled;
    if(values)options(i,values,obj[key]);else{
      i.type=type;
      if(type==='checkbox')i.checked=!!obj[key];
      else i.value=type==='datetime-local'?String(obj[key]??'').replace(' ','T'):Array.isArray(obj[key])?obj[key].join(', '):obj[key]??'';
      if(min!=null)i.min=min;if(step!=null)i.step=step;if(hint)i.placeholder=hint;
    }
    i.addEventListener(values||type==='checkbox'?'change':'input',()=>{
      let value=i.value;
      if(type==='checkbox')value=i.checked;
      else if(type==='number')value=i.value===''?null:Number(i.value);
      else if(type==='datetime-local')value=i.value||null;
      else if(Array.isArray(obj[key]))value=i.value.split(/[,，]+/).map(s=>s.trim()).filter(Boolean);
      obj[key]=value;mark();
    });return label(text,i);
  }
  function block(title,cls=''){const b=el('section','panel edit-block '+cls);b.append(el('h2','',title));return b;}
  function codeBox(parent,title,obj,key,kind){
    const wrap=el('details','code-box');wrap.append(el('summary','',title));if(key==='code')wrap.open=true;parent.append(wrap);
    const center=el('div','cm-wrap');wrap.append(center);
    const tools=el('div','button-row code-tools');const message=el('span','muted');message.setAttribute('role','status');
    const check=button('检查语法',async()=>{
      check.disabled=true;message.textContent='检查中…';
      try{const result=await onCheck(obj[key]||'',kind,obj.name||title);if(!dead)message.textContent=result.simulated?'离线预览不执行 Python 语法校验。':result.ok?'语法检查通过':String(result.error||'语法检查未通过');}
      catch(e){if(!dead)message.textContent=e.message;}
      finally{if(!dead)check.disabled=false;}
    },'btn-quiet','check');tools.append(check,message);wrap.append(tools);
    let cm;
    function mount(){
      if(cm||!wrap.open||dead)return;
      cm=new EditorView({doc:obj[key]||'',extensions:[minimalSetup,python(),pythonColors,EditorView.lineWrapping,EditorView.editable.of(!readOnly),EditorView.contentAttributes.of({'aria-label':title,...(readOnly?{'aria-readonly':'true'}:{})}),EditorView.updateListener.of(update=>{if(update.docChanged){obj[key]=update.state.doc.toString();mark();}})],parent:center});cms.add(cm);scope.set(wrap,cm);
    }
    for(let ancestor=wrap;ancestor&&ancestor!==doc;ancestor=ancestor.parentElement){if(ancestor.tagName==='DETAILS')ancestor.addEventListener('toggle',()=>{if(wrap.getClientRects().length&&center.getClientRects().length)mount();});}
    queueMicrotask(()=>{if(wrap.getClientRects().length&&center.getClientRects().length)mount();});
  }
  function removeSection(section){for(const wrap of section.querySelectorAll('.code-box')){const cm=scope.get(wrap);if(cm){cm.destroy();cms.delete(cm);scope.delete(wrap);}}for(const b of section.querySelectorAll('button'))locked.delete(b);section.remove();}
  const toolbar=el('div','edit-toolbar');const title=el('div');title.append(el('h1','',''+(fresh?'新建任务链':readOnly?'查看任务链':'编辑任务链')),el('p','muted',fresh?'定义调度方式，再添加任务与 Python 节点。':draft.name||draft.id));toolbar.append(title);
  const primary=el('div','button-row');primary.append(button('返回',onCancel,'btn-quiet','back'));
  const feedback=el('section','edit-feedback');feedback.setAttribute('role','status');feedback.hidden=true;
  function feedbackMessage(text,tone=''){feedback.className='edit-feedback '+tone;feedback.replaceChildren(el('p','',text));feedback.hidden=false;}
  function showValidation(report){
    const issues=[...(report.errors||[]).map(i=>[i,i.where==='结构'?'结构错误':'语法错误（仍可保存）']),...(report.warnings||[]).map(i=>[i,'提示'])];
    feedbackMessage(issues.length?'检查结果':'校验通过。',issues.length?'warning':'good');
    if(issues.length){const list=el('ul');for(const [item,label] of issues)list.append(el('li','',label+' · '+(item.where?item.where+'：':'')+(item.message||String(item))));feedback.append(list);}
  }
  const parts=()=>clone(draft);
  const validate=lock(button('校验',async()=>{if(busy)return;feedbackMessage('正在校验…');try{const result=await onValidate(parts());if(!dead)showValidation(result);}catch(e){if(!dead)feedbackMessage(e.message,'warning');}},'','check'));
  primary.append(validate);
  if(!readOnly){
    const save=lock(button('保存任务链',async()=>{
      if(busy)return;busy=true;locked.forEach(b=>b.disabled=true);const form=doc.querySelector('.edit-form');form.inert=true;
      feedbackMessage('正在保存…');
      try{await onSave(parts());}
      catch(e){if(!dead){feedbackMessage(e.message,'warning');if(e.details){const details=el('pre','conflict-detail',e.details);feedback.append(details);}}}
      finally{busy=false;if(!dead){locked.forEach(b=>b.disabled=isReadOnly()&&'write' in b.dataset);form.inert=false;}}
    },'btn-primary','check'));save.dataset.write='';primary.append(save);
  }
  toolbar.append(primary);doc.append(toolbar,feedback);
  const form=el('div','edit-form');doc.append(form);
  if(draft.running){const note=el('p','banner warning','当前运行仍使用启动时的版本；更改会在下次运行时生效。');form.append(note);}
  if(demo)form.append(el('p','banner','当前是离线预览。操作不会运行 Python、写入真实任务链或更改后端。'));
  const basics=block('基本信息');form.append(basics);
  const info=el('div','edit-grid');info.append(control('任务链名称',draft,'name',{hint:'例如：工作文件备份'}),control('任务链类型',draft,'kind',{values:[['normal','常规链'],['temp','临时链（成功后自动移除）']],disabled:readOnly}),control('启用调度',draft,'enabled',{type:'checkbox'}));basics.append(info);
  codeBox(basics,'链级初始化代码',draft,'preamble','chain');
  const schedule=draft.schedule ||= {mode:'manual'};
  const plan=block('调度计划');const fields=el('div','edit-grid');const mode=control('触发方式',schedule,'mode',{values:[['manual','手动触发'],['daily','每日定时'],['interval','固定间隔'],['once','指定时间']]});const extra=el('div','edit-schedule');fields.append(mode,extra);plan.append(fields);form.append(plan);
  function planFields(){const spec={daily:['每日时间（逗号分隔）','times',{hint:'08:30, 17:00'}],interval:['间隔（小时）','every_hours',{type:'number',min:'0.01',step:'any'}],once:['触发时间（本地时间）','at',{type:'datetime-local',step:'1'}]}[schedule.mode];extra.replaceChildren(...(spec?[control(spec[0],schedule,spec[1],spec[2])]:[el('p','muted','不自动触发；可随时在任务链页面手动运行。')]));}
  mode.querySelector('select').addEventListener('change',planFields);planFields();
  const tasks=block('任务与节点');const taskList=el('div','task-edit-list');tasks.append(el('p','muted','按顺序组织任务和节点。跳转目标显示名称，保存的是同任务中节点的 ID。'),taskList);form.append(tasks);
  const showNoTasks=()=>{const found=taskList.querySelector('.no-tasks');if(!draft.tasks.length&&!found)taskList.append(el('p','no-tasks muted','还没有任务。'));else if(draft.tasks.length&&found)found.remove();};
  function renderTask(task,opened=false){
    const detail=el('details','task-edit');detail.open=opened;const title=el('summary','',task.name||'未命名任务');detail.append(title);taskList.append(detail);
    const body=el('div','edit-nest');detail.append(body);const props=el('div','edit-grid');const name=control('任务名称',task,'name');name.querySelector('input').addEventListener('input',()=>{title.textContent=task.name||'未命名任务';});props.append(name,control('重试次数',task,'retry',{type:'number',min:0,step:1}),control('启用任务',task,'enabled',{type:'checkbox'}));body.append(props);
    codeBox(body,'任务级初始化代码',task,'preamble','task');
    const list=el('div','node-edit-list');body.append(list);const rows=new Map();
    const update=()=>{for(const [node,row] of rows){row.summary.textContent=node.name||'未命名节点';for(const [key,sel] of row.jumps){const opts=[['','按默认规则'],...task.nodes.filter(n=>n.id).map(n=>[n.id,n.name||n.id])];if(node[key]&&!opts.some(([id])=>id===node[key]))opts.push([node[key],'目标不存在：'+node[key]]);options(sel,opts,node[key]);}}};
    function renderNode(node,opened=false){
      const n=el('details','node-edit');n.open=opened;const summary=el('summary','',node.name||'未命名节点');n.append(summary);list.append(n);const box=el('div','edit-nest');n.append(box);
      const args=el('div','edit-grid');const name=control('节点名称',node,'name');name.querySelector('input').addEventListener('input',update);
      args.append(name,control('启用节点',node,'enabled',{type:'checkbox'}),control('允许从此节点开始',node,'expose',{type:'checkbox'}));box.append(args);
      codeBox(box,'Python 节点代码',node,'code','node');
      const behavior=el('details','node-behavior');behavior.append(el('summary','','跳转、失败与运行上限'));box.append(behavior);
      const settings=el('div','edit-grid');const jumps=['next','on_error'].map((key,i)=>{const sel=el('select');sel.disabled=readOnly;sel.addEventListener('change',()=>{node[key]=sel.value||null;mark();});settings.append(label(i?'失败后跳转':'成功后跳转',sel));return [key,sel];});
      settings.append(control('默认失败处理',node,'on_fail',{values:[['next','尝试下一节点'],['task','结束当前任务']]}),control('最大访问次数',node,'max_visits',{type:'number',min:1,step:1}));behavior.append(settings,el('p','muted','新节点需要先保存，才能作为跳转目标。'));
      if(!readOnly)box.append(lock(button('移除节点',()=>{task.nodes=task.nodes.filter(v=>v!==node);rows.delete(node);removeSection(n);mark();update();},'btn-quiet')));
      rows.set(node,{summary,jumps});if(opened)name.querySelector('input').focus();
    }
    for(const node of task.nodes)renderNode(node);update();
    if(!readOnly){const buttons=el('div','button-row');buttons.append(lock(button('添加节点',()=>{const node=emptyNode();task.nodes.push(node);renderNode(node,true);update();mark();},'','plus')),lock(button('移除任务',()=>{draft.tasks=draft.tasks.filter(v=>v!==task);removeSection(detail);showNoTasks();mark();},'btn-quiet')));body.append(buttons);}
    if(opened)name.querySelector('input').focus();
  }
  if(!readOnly)tasks.append(lock(button('添加任务',()=>{const t=emptyTask();draft.tasks.push(t);showNoTasks();renderTask(t,true);mark();},'','plus')));
  draft.tasks ||= [];for(const task of draft.tasks)renderTask(task);showNoTasks();
  if(!fresh&&!readOnly){
    const danger=block('移除任务链','edit-danger');
    const remove=lock(button('删除任务链',onDelete,'btn-danger'));remove.dataset.write='';
    danger.append(el('p','muted',demo?'此操作只会移除浏览器中的演示配置。':'任务链将送往回收站，不会停止当前运行。'),remove);form.append(danger);
  }
  host.replaceChildren(doc);
  return ()=>{dead=true;for(const cm of cms)cm.destroy();cms.clear();scope.clear();};
}
