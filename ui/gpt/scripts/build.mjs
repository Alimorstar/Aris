import {build} from 'esbuild';
import {mkdir, readFile, readdir, writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import path from 'node:path';

const root=fileURLToPath(new URL('../',import.meta.url));
const template=await readFile(path.join(root,'src/index.html'),'utf8');
const bundle=await build({absWorkingDir:root,entryPoints:['src/app.js'],outdir:'dist/bundle',bundle:true,write:false,format:'iife',target:'chrome109',legalComments:'none',metafile:true,minify:true});
const js=bundle.outputFiles.find(f=>f.path.endsWith('.js')).text;
const css=bundle.outputFiles.find(f=>f.path.endsWith('.css')).text;
// Retain the license text of every bundled npm module.
const modules=[...new Set(Object.keys(bundle.metafile.inputs).filter(p=>p.startsWith('node_modules/')).map(p=>p.match(/^node_modules\/(@[^/]+\/[^/]+|[^/]+)/)?.[1]).filter(Boolean))].sort();
const license=[];
for(const pkg of modules){const dir=path.join(root,'node_modules',pkg);const name=(await readdir(dir)).find(f=>/^licen[sc]e(?:\.|$)/i.test(f));if(!name)throw Error('License text not found for '+pkg);license.push(pkg+'\n'+await readFile(path.join(dir,name),'utf8'));}
const notices=license.join('\n\n');
const put=(dir,name,data)=>writeFile(path.join(dir,name),data,'utf8');
const html=(theme,styles,script)=>template.replace('__THEME__',theme).replace('<!--ARIS_STYLE-->',()=>styles).replace('<!--ARIS_SCRIPT-->',()=>script);
const native=path.join(root,'dist/native');await mkdir(native,{recursive:true});
await Promise.all([put(native,'index.html',html('day','<link rel="stylesheet" href="./app.css">','<script defer src="./app.js"></script>').replace('<html ','<html data-runtime="desktop" ')),put(native,'app.js',js),put(native,'app.css',css),put(native,'THIRD-PARTY-LICENSES.txt',notices)]);
if(!process.argv.includes('--native')){
  const folder=path.join(root,'preview');await mkdir(folder,{recursive:true});
  const inlineScript='<script>'+js.replace(/<\/script/gi,'<\\/script')+'</script>';
  const credits='\n<!-- Bundled third-party licenses\n'+notices.replace(/--/g,'—')+'\n-->\n';
  await Promise.all([put(folder,'Aris-日间.html',html('day','<style>'+css+'</style>',inlineScript)+credits),put(folder,'Aris-夜航.html',html('night','<style>'+css+'</style>',inlineScript)+credits)]);
}
console.log('Aris frontend built: '+(process.argv.includes('--native')?'dist/native':'dist/native + preview (standalone light/dark)'));
