import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

function luminance(hex){
  return hex.match(/../g).map(v=>parseInt(v,16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0);
}
function contrast(ink,paper){const a=luminance(ink),b=luminance(paper);return (Math.max(a,b)+.05)/(Math.min(a,b)+.05);}
test('both themes keep text, labels and primary actions above 4.5:1 contrast',async()=>{
  const source=await readFile(new URL('../src/theme.css',import.meta.url),'utf8');
  const matches=[...source.matchAll(/^:root(?:\[data-theme=night\])?\{([^}]+)\}/gm)].slice(0,2);
  assert.equal(matches.length,2);
  for(const [,tokens] of matches){
    const palette=Object.fromEntries([...tokens.matchAll(/--([\w-]+):#([\da-f]{3}|[\da-f]{6})(?:;|$)/gi)].map(([,k,v])=>[k,v.length===3?[...v].map(c=>c+c).join(''):v]));
    const pairs=[['text','bg'],['text','surface'],['muted','surface'],['muted','hero'],['on-accent','accent'],['accent','accent-soft'],['success','success-soft'],['warning','warning-soft'],['danger','danger-soft']];
    for(const [a,b] of pairs)assert.ok(contrast(palette[a],palette[b])>=4.5,a+' / '+b);
  }
});
