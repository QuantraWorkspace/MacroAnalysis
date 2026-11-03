// Keep authored TypeScript modules separate, and ship one browser-safe inline bundle.
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '..');
const output = path.join(root, 'electron', 'ui', 'dist', 'renderer.js');

// Stylesheet: authored as ordered partials in electron/ui/styles/ (NN-name.css), joined byte-for-byte into
// electron/ui/style.css, which build_dashboard.py and the UI harness inline into the page.
function buildStyles() {
  const dir = path.join(root, 'electron', 'ui', 'styles');
  const parts = fs.readdirSync(dir).filter(f => f.endsWith('.css')).sort();
  if (!parts.length) throw new Error('No stylesheet partials found in electron/ui/styles.');
  const css = parts.map(f => fs.readFileSync(path.join(dir, f), 'utf8')).join('');
  const out = path.join(root, 'electron', 'ui', 'style.css');
  const temporary = `${out}.${process.pid}.tmp`;
  fs.writeFileSync(temporary, css);
  fs.renameSync(temporary, out);
  console.log(`Built styles: electron/ui/style.css from ${parts.length} partials`);
}

async function main() {
  buildStyles();
  let esbuild: any;
  try {
    esbuild = require('esbuild');
  } catch (error) {
    if (error.code !== 'MODULE_NOT_FOUND') throw error;
    throw new Error('Renderer build dependency esbuild is missing. Run npm install in the project directory, then build again.');
  }

  const result = await esbuild.build({
    absWorkingDir: root,
    entryPoints: ['electron/ui/app.ts'],
    outfile: output,
    tsconfig: 'tsconfig.renderer.json',
    bundle: true,
    platform: 'browser',
    format: 'iife',
    target: 'es2022',
    banner: { js: '"use strict";' },
    charset: 'utf8',
    legalComments: 'none',
    write: false,
    logLevel: 'silent',
  });
  const javascript = result.outputFiles[0].text;
  if (/<\/script/i.test(javascript)) {
    throw new Error('Renderer output contains an unsafe closing script tag and cannot be embedded in the dashboard.');
  }
  fs.mkdirSync(path.dirname(output), { recursive: true });
  const temporary = `${output}.${process.pid}.tmp`;
  fs.writeFileSync(temporary, javascript);
  fs.renameSync(temporary, output);
  console.log('Built renderer: electron/ui/dist/renderer.js');
}

main().catch(error => {
  console.error(`Renderer build failed: ${error.message}`);
  process.exitCode = 1;
});
