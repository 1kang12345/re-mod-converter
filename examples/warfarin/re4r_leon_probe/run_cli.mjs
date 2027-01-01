import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const CLI = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../re6-mod-assistant/cli.mjs');
// usage: node run_cli.mjs <outfile> <cli args...>
const [outfile, ...args] = process.argv.slice(2);
const r = spawnSync(process.execPath, [CLI, ...args], { encoding: 'buffer', maxBuffer: 64 * 1024 * 1024 });
if (r.stdout?.length) fs.writeFileSync(outfile, r.stdout);
if (r.stderr?.length) fs.appendFileSync(outfile + '.stderr', r.stderr);
console.log('exit', r.status, 'bytes', r.stdout?.length || 0, 'out', outfile);
process.exit(r.status ?? 1);
