// Keep authored TypeScript modules separate, and ship one browser-safe inline bundle.
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '..');
const output = path.join(root, 'electron', 'ui', 'dist', 'renderer.js');

async function main() {
  let esbuild;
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
