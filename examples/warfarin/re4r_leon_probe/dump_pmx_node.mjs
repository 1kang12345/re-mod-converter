import fs from 'node:fs';
import { parsePmxFile } from '../../../re6-mod-assistant/lib/pmx.js';
const d = parsePmxFile(String.raw`D:\re6test\warfarin\extracted\Warfarin\Warfarin.pmx`);
// bones / materials may hold full data; keep essential fields
const out = {
  encoding:d.encoding, modelName:d.modelName, counts:{vertexCount:d.vertexCount, triangleCount:d.triangleCount, materialCount:d.materialCount, boneCount:d.boneCount, textureCount:d.textureCount},
  materials:d.materials, textures:d.textures, bones:d.bones
};
fs.writeFileSync(String.raw`D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon\meta\pmx_node_clean.json`, JSON.stringify(out, null, 2));
console.log('keys', Object.keys(d)); console.log('bone sample', JSON.stringify(d.bones.slice(10,16))); console.log('material sample', JSON.stringify(d.materials.slice(0,2))); console.log('textures', JSON.stringify(d.textures));
