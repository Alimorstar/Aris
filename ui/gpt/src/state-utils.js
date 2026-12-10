const deepEqual=(a,b)=>{
  if(Object.is(a,b))return true;
  if(!a||!b||typeof a!=='object'||typeof b!=='object'||Array.isArray(a)!==Array.isArray(b))return false;
  const keys=Object.keys(a);return keys.length===Object.keys(b).length&&keys.every(k=>Object.hasOwn(b,k)&&deepEqual(a[k],b[k]));
};
const object=v=>v&&typeof v==='object'&&!Array.isArray(v);
const uniqueRows=v=>Array.isArray(v)&&v.every(x=>object(x)&&typeof x.id==='string'&&x.id)&&new Set(v.map(x=>x.id)).size===v.length;
export function mergeDraft(base,draft,latest){
  const conflicts=[];
  const metadata=new Set(['id','schema','created_at','updated_at','rev','running']);
  function merge(b,d,l,path){
    if(deepEqual(b,d))return l;
    if(deepEqual(b,l)||deepEqual(d,l))return d;
    if(object(b)&&object(d)&&object(l)){
      const keys=new Set([...Object.keys(b),...Object.keys(d),...Object.keys(l)]);
      return Object.fromEntries([...keys].map(k=>[k,!path&&metadata.has(k)?l[k]:merge(b[k],d[k],l[k],path?path+'.'+k:k)]).filter(([,v])=>v!==undefined));
    }
    if(uniqueRows(b)&&uniqueRows(d)&&uniqueRows(l)&&deepEqual(b.map(x=>x.id),d.map(x=>x.id))&&deepEqual(b.map(x=>x.id),l.map(x=>x.id)))return l.map((x,i)=>merge(b[i],d[i],x,path+'['+x.id+']'));
    conflicts.push(path||'任务链');return d;
  }
  return {chain:merge(base,draft,latest,''),conflicts};
}
export const LOG_LIMIT=2000;
export const logIdentity=l=>JSON.stringify([l.ts,l.chain_id,l.run_id,l.task_id,l.node_id,l.level,l.msg]);
export function appendSnapshot(snapshot,buffer) {
  // Keep multiple identical lines within either source; suppress only overlap between sources.
  const overlap=new Map();for(const row of snapshot)overlap.set(logIdentity(row),(overlap.get(logIdentity(row))||0)+1);
  const tail=buffer.filter(row=>{const key=logIdentity(row), count=overlap.get(key)||0;if(count)overlap.set(key,count-1);return !count;});
  return [...snapshot,...tail].sort((a,b)=>Number(a.ts)-Number(b.ts)).slice(-LOG_LIMIT);
}
export function virtualWindow(length,offset,height,rowHeight=32,overscan=7){
  const start=Math.min(length,Math.max(0,Math.floor(offset/rowHeight)-overscan));
  return {start,end:Math.min(length,start+Math.ceil(height/rowHeight)+2*overscan),size:length*rowHeight};
}
