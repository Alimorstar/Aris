import { createRequire } from 'node:module';
import { readFileSync, writeFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
process.chdir(dirname(fileURLToPath(import.meta.url)));
const req = createRequire(resolve('../ui/gpt/package.json'));
const result = await req('esbuild').build({
  entryPoints: ['code-entry.js'],
  nodePaths: [resolve('../ui/gpt/node_modules')],
  outfile: 'assets/codemirror.js',
  bundle: true,
  metafile: true,
  minify: true,
  format: 'iife',
  target: 'es2021',
});
const pkgs = new Set();
for (const file of Object.keys(result.metafile.inputs)) {
  const match = file.match(/node_modules\/((?:@[^/]+\/)?[^/]+)/);
  if (match) pkgs.add(match[1]);
}
writeFileSync(
  'assets/licenses.txt',
  [...pkgs]
    .map((pkg) => pkg + '\n' + readFileSync('../ui/gpt/node_modules/' + pkg + '/LICENSE', 'utf8'))
    .join('\n\n'),
);
