// Pack the browser edition without external scripts, network access or installation.
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname } from 'node:path';
process.chdir(dirname(fileURLToPath(import.meta.url)));
const read = (file) => readFileSync(file, 'utf8');
function inline(file) {
  return read(file)
    .replace(
      /<script src="([^"]+)"><\/script>/g,
      (_, src) => '<script>' + read(src).replace(/<\/script/gi, '<\\/script') + '</script>',
    )
    .replace(/<link rel="stylesheet" href="([^"]+)">/g, (_, src) => '<style>' + read(src) + '</style>');
}
const docs = inline('manual.html').replace(
  '<head>',
  () =>
    '<head><script>document.documentElement.dataset.theme=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light"</script>',
);
const pack = inline('index.html').replace(
  '</body>',
  () =>
    '<textarea id="embedded-manual" hidden>' +
    docs.replaceAll('&', '&amp;').replaceAll('<', '&lt;') +
    '</textarea></body>',
);
writeFileSync('Aris.html', pack + '\n<!--\n' + read('assets/licenses.txt').replaceAll('--', '—') + '\n-->');
