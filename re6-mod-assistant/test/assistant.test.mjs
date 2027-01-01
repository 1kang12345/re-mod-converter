import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import zlib from 'node:zlib'
import { execFileSync, spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

import { listArchiveEntries, readArchiveEntry, findSevenZip } from '../lib/archive.js'
import { parsePmxBuffer } from '../lib/pmx.js'
import { parseWavHeader, classifyAudioName, inspectAudioCatalog } from '../lib/wav.js'
import { mapSkeleton, generateMappingPresetJson, classifySourceBone } from '../lib/bone-mapper.js'
import { getProfile, listProfiles, detectGameFromEntries } from '../lib/profiles/index.js'
import { registerMasterEntry, listRegisteredMasters, resolveMaster } from '../lib/registry.js'
import { scanExamples } from '../lib/scanner.js'
import { verifyPackage, parseFluffyInstalledIni } from '../lib/verifier.js'
import { runModTool, runRe6Tool } from '../lib/tool.js'

const TEST_DIR = path.dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = path.resolve(TEST_DIR, '..')

// ---------------------------------------------------------------------------
// Synthetic fixture builders (ZIP, PMX 2.0, WAV)
// ---------------------------------------------------------------------------

function crc32(buf) {
  let c = 0xffffffff
  for (let i = 0; i < buf.length; i += 1) {
    c ^= buf[i]
    for (let k = 0; k < 8; k += 1) c = (c >>> 1) ^ (0xedb88320 & (-(c & 1)))
  }
  return (c ^ 0xffffffff) >>> 0
}

function buildZip(files, compress = true) {
  const localParts = []
  const centralParts = []
  let offset = 0
  for (const { name, content } of files) {
    const nameBuf = Buffer.from(name, 'utf8')
    const dataBuf = Buffer.isBuffer(content) ? content : Buffer.from(String(content), 'utf8')
    const crc = crc32(dataBuf)
    const payload = compress ? zlib.deflateRawSync(dataBuf) : dataBuf
    const method = compress ? 8 : 0

    const local = Buffer.alloc(30)
    local.writeUInt32LE(0x04034b50, 0)
    local.writeUInt16LE(20, 4)
    local.writeUInt16LE(0x0800, 6)
    local.writeUInt16LE(method, 8)
    local.writeUInt32LE(crc, 14)
    local.writeUInt32LE(payload.length, 18)
    local.writeUInt32LE(dataBuf.length, 22)
    local.writeUInt16LE(nameBuf.length, 26)
    local.writeUInt16LE(0, 28)
    localParts.push(local, nameBuf, payload)

    const central = Buffer.alloc(46)
    central.writeUInt32LE(0x02014b50, 0)
    central.writeUInt16LE(20, 4)
    central.writeUInt16LE(20, 6)
    central.writeUInt16LE(0x0800, 8)
    central.writeUInt16LE(method, 10)
    central.writeUInt32LE(crc, 16)
    central.writeUInt32LE(payload.length, 20)
    central.writeUInt32LE(dataBuf.length, 24)
    central.writeUInt16LE(nameBuf.length, 28)
    central.writeUInt16LE(0, 30)
    central.writeUInt16LE(0, 32)
    central.writeUInt32LE(offset, 42)
    centralParts.push(central, nameBuf)

    offset += local.length + nameBuf.length + payload.length
  }
  const centralBuf = Buffer.concat(centralParts)
  const eocd = Buffer.alloc(22)
  eocd.writeUInt32LE(0x06054b50, 0)
  eocd.writeUInt16LE(files.length, 8)
  eocd.writeUInt16LE(files.length, 10)
  eocd.writeUInt32LE(centralBuf.length, 12)
  eocd.writeUInt32LE(offset, 16)
  return Buffer.concat([...localParts, centralBuf, eocd])
}

function buildPmxText(str) {
  const b = Buffer.from(str, 'utf8')
  const len = Buffer.alloc(4)
  len.writeInt32LE(b.length, 0)
  return Buffer.concat([len, b])
}

function buildSyntheticPmx({ armDropY = -1.0 } = {}) {
  const parts = []
  const push = (buf) => parts.push(buf)
  const i32 = (v) => { const b = Buffer.alloc(4); b.writeInt32LE(v, 0); return b }
  const f32 = (v) => { const b = Buffer.alloc(4); b.writeFloatLE(v, 0); return b }
  const u16 = (v) => { const b = Buffer.alloc(2); b.writeUInt16LE(v, 0); return b }
  const i16 = (v) => { const b = Buffer.alloc(2); b.writeInt16LE(v, 0); return b }
  const u8 = (v) => Buffer.from([v])

  // Header: PMX 2.0, UTF-8, 0 addUV, 2-byte indices everywhere
  push(Buffer.from('PMX ', 'ascii'))
  push(f32(2.0))
  push(u8(8))
  push(Buffer.from([1, 0, 2, 2, 2, 2, 2, 2]))
  push(buildPmxText('测试角色'))
  push(buildPmxText('TestChar'))
  push(buildPmxText('unit test fixture'))
  push(buildPmxText(''))

  // 4 vertices: v0 -> bone 0 (BDEF1), v1 -> bone 1+2 (BDEF2), v2 -> bone 6 (BDEF1 hair), v3 -> unweighted (-1)
  push(i32(4))
  const verts = [
    { p: [0, 0, 0], type: 0, b: [0] },
    { p: [1, 10, 0], type: 1, b: [1, 2], w: 0.6 },
    { p: [-1, 18, 0], type: 0, b: [6] },
    { p: [0, 19, 0], type: 0, b: [-1] },
  ]
  for (const v of verts) {
    push(f32(v.p[0])); push(f32(v.p[1])); push(f32(v.p[2]))
    push(f32(0)); push(f32(1)); push(f32(0))
    push(f32(0)); push(f32(0))
    push(u8(v.type))
    if (v.type === 0) {
      push(i16(v.b[0]))
    } else {
      push(i16(v.b[0])); push(i16(v.b[1])); push(f32(v.w))
    }
    push(f32(1.0))
  }

  // 6 face indices (2 triangles)
  push(i32(6))
  for (const idx of [0, 1, 2, 1, 2, 3]) push(u16(idx))

  // 2 textures
  push(i32(2))
  push(buildPmxText('tex/body.png'))
  push(buildPmxText('tex/missing_glass.png'))

  // 2 materials: opaque body + translucent glass overlay
  push(i32(2))
  const mats = [
    { name: 'Body', en: 'Body', alpha: 1.0, tex: 0, faces: 3 },
    { name: '表情_glass', en: 'Highlight', alpha: 0.5, tex: 1, faces: 3 },
  ]
  for (const m of mats) {
    push(buildPmxText(m.name)); push(buildPmxText(m.en))
    push(f32(1)); push(f32(1)); push(f32(1)); push(f32(m.alpha))
    push(Buffer.alloc(12 + 4 + 12)) // spec + power + ambient
    push(u8(0x01)) // double sided
    push(Buffer.alloc(16 + 4)) // edge color + size
    push(i16(m.tex))
    push(i16(-1))
    push(u8(0))
    push(u8(1))
    push(u8(0))
    push(buildPmxText(''))
    push(i32(m.faces))
  }

  // 8 bones (core + arms in A-pose or T-pose + hair + unknown weighted)
  const bones = [
    { name: '下半身', en: 'hips', pos: [0, 10, 0], parent: -1 },
    { name: '上半身', en: 'spine', pos: [0, 12, 0], parent: 0 },
    { name: '左腕', en: 'arm_l', pos: [2, 15, 0], parent: 1 },
    { name: '左ひじ', en: 'elbow_l', pos: [3, 15 + armDropY, 0], parent: 2 },
    { name: '右腕', en: 'arm_r', pos: [-2, 15, 0], parent: 1 },
    { name: '右ひじ', en: 'elbow_r', pos: [-3, 15 + armDropY, 0], parent: 4 },
    { name: '前髪1', en: 'front_hair', pos: [0, 18, 1], parent: 1 },
    { name: 'MysticGizmo', en: 'MysticGizmo', pos: [0, 14, 0], parent: 1 },
  ]
  push(i32(bones.length))
  for (const b of bones) {
    push(buildPmxText(b.name)); push(buildPmxText(b.en))
    push(f32(b.pos[0])); push(f32(b.pos[1])); push(f32(b.pos[2]))
    push(i16(b.parent))
    push(i32(0))
    push(u16(0x0002 | 0x0004)) // rotatable + translatable, tail offset
    push(Buffer.alloc(12))
  }

  // 1 morph
  push(i32(1))
  push(buildPmxText('あ')); push(buildPmxText('a'))
  push(u8(3)); push(u8(1)); push(i32(0))

  return Buffer.concat(parts)
}

function buildSyntheticWav(sampleRate = 48000, channels = 1, durationSec = 1.0) {
  const bitsPerSample = 16
  const dataBytes = Math.round(sampleRate * channels * (bitsPerSample / 8) * durationSec)
  const buf = Buffer.alloc(44 + dataBytes)
  buf.write('RIFF', 0, 'ascii')
  buf.writeUInt32LE(36 + dataBytes, 4)
  buf.write('WAVE', 8, 'ascii')
  buf.write('fmt ', 12, 'ascii')
  buf.writeUInt32LE(16, 16)
  buf.writeUInt16LE(1, 20)
  buf.writeUInt16LE(channels, 22)
  buf.writeUInt32LE(sampleRate, 24)
  buf.writeUInt32LE(sampleRate * channels * 2, 28)
  buf.writeUInt16LE(channels * 2, 32)
  buf.writeUInt16LE(bitsPerSample, 34)
  buf.write('data', 36, 'ascii')
  buf.writeUInt32LE(dataBytes, 40)
  return buf
}

function makeTempDir(prefix) {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix))
}

// ---------------------------------------------------------------------------
// Unit tests
// ---------------------------------------------------------------------------

test('PMX deep parser extracts bounds, weights, pose, materials, textures, and bones', () => {
  const pmx = parsePmxBuffer(buildSyntheticPmx({ armDropY: -1.0 }))
  assert.equal(pmx.vertexCount, 4)
  assert.equal(pmx.triangleCount, 2)
  assert.equal(pmx.boneCount, 8)
  assert.equal(pmx.weights.unweightedVertices, 1)
  assert.equal(pmx.weights.weightedBoneCount, 4)
  assert.equal(pmx.pose.detected, 'A-pose')
  assert.equal(pmx.pose.leftArmAngleDeg, -45)
  assert.equal(pmx.materials[1].isTranslucent, true)
  assert.equal(pmx.materials[1].isOverlayLike, true)
  assert.equal(pmx.materials[0].uniqueVertexCount, 3)
  assert.equal(pmx.materials[0].doubleSidedVertices, 6)
  assert.deepEqual(pmx.textures, ['tex/body.png', 'tex/missing_glass.png'])

  const tpose = parsePmxBuffer(buildSyntheticPmx({ armDropY: 0.0 }))
  assert.equal(tpose.pose.detected, 'T-pose')

  const raisedArms = parsePmxBuffer(buildSyntheticPmx({ armDropY: 1.0 }))
  assert.equal(raisedArms.pose.detected, 'unknown')
})

test('PMX parser handles bones with combined 0x0300 rotation+translation inherit flags', () => {
  const buf = buildSyntheticPmx({ armDropY: -1.0 })
  // Build a minimal PMX 2.0 with 1 bone having flags = 0x0100 | 0x0200 (0x0300 = single parent+rate record)
  const parts = []
  const push = (b) => parts.push(b)
  const i32 = (v) => { const b = Buffer.alloc(4); b.writeInt32LE(v, 0); return b }
  const f32 = (v) => { const b = Buffer.alloc(4); b.writeFloatLE(v, 0); return b }
  const u16 = (v) => { const b = Buffer.alloc(2); b.writeUInt16LE(v, 0); return b }
  const i16 = (v) => { const b = Buffer.alloc(2); b.writeInt16LE(v, 0); return b }
  const u8 = (v) => Buffer.from([v])
  push(Buffer.from('PMX ', 'ascii'))
  push(f32(2.0)); push(u8(8)); push(Buffer.from([1, 0, 2, 2, 2, 2, 2, 2]))
  push(buildPmxText('AppendTest')); push(buildPmxText('AppendTest')); push(buildPmxText('')); push(buildPmxText(''))
  push(i32(0)) // 0 verts
  push(i32(0)) // 0 faces
  push(i32(0)) // 0 textures
  push(i32(0)) // 0 materials
  push(i32(2)) // 2 bones: bone 0 plain, bone 1 with 0x0300 (rot + trans inherit -> 1 record of 2+4=6 bytes!)
  push(buildPmxText('頭')); push(buildPmxText('head'))
  push(f32(0)); push(f32(16)); push(f32(0)); push(i16(-1)); push(i32(0)); push(u16(0x0002)); push(Buffer.alloc(12))
  push(buildPmxText('ハロー')); push(buildPmxText('halo'))
  push(f32(0)); push(f32(19)); push(f32(0)); push(i16(0)); push(i32(0)); push(u16(0x0302)); push(Buffer.alloc(12))
  push(i16(0)); push(f32(1.0)) // single append record
  push(i32(0)) // 0 morphs
  const parsed = parsePmxBuffer(Buffer.concat(parts))
  assert.equal(parsed.boneCount, 2)
  assert.equal(parsed.bones[1].name, 'ハロー')
  assert.equal(parsed.bones[1].isAppend, true)
  assert.equal(classifySourceBone({ name: 'ハロー' }).category, 'accessory')
  assert.equal(classifySourceBone({ name: 'ポニーテール1' }).category, 'hair')
})

test('WAV parser and audio classifier work without reading full payload', () => {
  const wav = parseWavHeader(buildSyntheticWav(48000, 1, 1.5))
  assert.equal(wav.valid, true)
  assert.equal(wav.sampleRate, 48000)
  assert.equal(wav.channels, 1)
  assert.equal(wav.durationSec, 1.5)
  assert.equal(parseWavHeader(Buffer.from('NOT_A_WAV')).valid, false)

  assert.equal(classifyAudioName('sprint_gasp_01.wav'), 'sprint')
  assert.equal(classifyAudioName('heavy_damage_02.wav'), 'hurt_heavy')
  assert.equal(classifyAudioName('death_03.wav'), 'death')
  const catalog = inspectAudioCatalog([
    { name: 'attack_01.wav' },
    { name: 'dying_01.wav' },
  ], { readHeader: () => wav })
  assert.equal(catalog.wavInspected, 2)
  assert.equal(catalog.totalDurationSec, 3)
})

test('Bone mapper handles multilingual X->Y presets and ancestor folding', () => {
  const re6 = getProfile('re6')
  const re4r = getProfile('re4r')
  const bones = [
    { index: 0, name: '下半身', parentIndex: -1, vertexCount: 500 },
    { index: 1, name: '上半身', parentIndex: 0, vertexCount: 400 },
    { index: 2, name: '左手首', parentIndex: 1, vertexCount: 100 },
    { index: 3, name: '左人指１', parentIndex: 2, vertexCount: 40 },
    { index: 4, name: '前髪1', parentIndex: 1, vertexCount: 80 },
    { index: 5, name: 'CustomBackPack', parentIndex: 1, vertexCount: 60 },
    { index: 6, name: '左足IK', parentIndex: -1, isIk: true, vertexCount: 0 },
  ]
  const mapRe6 = mapSkeleton(bones, re6.pipelines.ada51.targetSkeleton)
  assert.equal(mapRe6.stats.foldedFingers, 1)
  assert.equal(mapRe6.stats.secondaryBones, 1)
  assert.equal(mapRe6.stats.helperBones, 1)
  assert.equal(mapRe6.unknownWeightedBones.length, 1)
  assert.equal(mapRe6.unknownWeightedBones[0].suggestedAncestorTarget, 'spine_0')

  const mapRe4r = mapSkeleton(bones, re4r.pipelines.fluffy_re_engine.targetSkeleton)
  assert.equal(mapRe4r.stats.foldedFingers, 0)
  assert.equal(mapRe4r.directMap['左人指１'], 'l_hand_index_0')

  const preset = generateMappingPresetJson(mapRe4r)
  assert.equal(preset.directMap['左人指１'], 'l_hand_index_0')
  assert.equal(preset.foldToAncestorMap['前髪1'], 'spine_0')
  assert.equal(classifySourceBone({ name: '腰キャンセル左' }).category, 'helper')
  assert.equal(classifySourceBone({ name: '+右足D' }).canonical, 'upper_leg_r')
  assert.equal(classifySourceBone({ name: '+左足D' }).canonical, 'upper_leg_l')
  assert.equal(classifySourceBone({ name: '+右ひざD' }).canonical, 'lower_leg_r')
  assert.equal(classifySourceBone({ name: '+左足首D' }).canonical, 'foot_l')
  assert.equal(classifySourceBone({ name: '+右足先EX' }).canonical, 'toe_r')
})

test('Profiles support aliases, directional target detection, and custom JSON profiles', () => {
  const re6 = getProfile('生化6')
  assert.equal(re6.id, 're6')
  assert.equal(re6.detectTarget('Ada_for_Leon.zip'), 'leon')
  assert.equal(re6.detectTarget('Leon_as_Ada.zip'), 'ada')
  assert.equal(re6.detectTarget('克里斯替换雪莉.zip'), 'sherry')

  const re4r = getProfile('生化4')
  assert.equal(re4r.id, 're4r')
  assert.equal(re4r.inferTargetFromEntries(['natives/STM/_Chainsaw/Character/ch/cha3/cha300.mesh.221108797']), 'ada')
  assert.equal(detectGameFromEntries(['natives/STM/_Chainsaw/Character/ch/cha0/cha000.mesh.221108797']), 're4r')
  assert.equal(detectGameFromEntries(['ModRoot/uPl00LeonUsa.arc']), 're6')

  // Custom JSON profile test
  const tmp = makeTempDir('mod-custom-prof-')
  try {
    fs.mkdirSync(path.join(tmp, 'profiles'), { recursive: true })
    fs.writeFileSync(path.join(tmp, 'profiles', 'dmc5.json'), JSON.stringify({
      id: 'dmc5',
      name: 'Devil May Cry 5',
      zhName: '鬼泣5',
      engine: 'RE Engine',
      aliases: ['dmc5', '鬼泣5'],
      characterOrder: ['vergil'],
      characters: { vergil: { id: 'vergil', zh: '维吉尔', en: 'Vergil', slot: 'pl0300', aliases: ['vergil', '维吉尔'] } },
    }))
    const list = listProfiles(tmp)
    assert.ok(list.some((p) => p.id === 'dmc5'))
    const dmc5 = getProfile('鬼泣5', tmp)
    assert.equal(dmc5.detectTarget('某角色替换维吉尔'), 'vergil')
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('Scanner reads top-level ZIPs, skips aggregate bundles, and links deliverables evidence', () => {
  const tmp = makeTempDir('mod-scan-')
  try {
    const examplesDir = path.join(tmp, 'examples')
    const acceptedDir = path.join(tmp, 'deliverables')
    fs.mkdirSync(examplesDir, { recursive: true })
    fs.mkdirSync(acceptedDir, { recursive: true })

    // Top-level single Ada RE6 mod (9 ARCs + 2 TEX + modinfo)
    const adaArcs = [
      'uPl06AdaA.arc', 'uPl06HeadAdaA.arc', 'uPl06HandLeftAdaA.arc', 'uPl06HandRightAdaA.arc', 'uPl06AcHeadAdaA.arc',
      'uPlTex0600_0.arc', 'uPlTex0600_1.arc', 'uPlTex0600_2.arc', 'MenuAda.arc',
    ]
    const adaFiles = [
      { name: 'AliceAda/modinfo.ini', content: 'name=Alice替换艾达\nversion=1.0.0\n' },
      ...adaArcs.map((a) => ({ name: `AliceAda/${a}`, content: 'ARC' })),
      { name: 'AliceAda/alice_atlas.tex', content: 'TEX' },
      { name: 'AliceAda/alice_flat.tex', content: 'TEX' },
    ]
    fs.writeFileSync(path.join(examplesDir, 'Alice替换艾达.zip'), buildZip(adaFiles))

    // Aggregate zip containing two nested zips -> should be skipped automatically
    const aggZip = buildZip([
      { name: 'mod1.zip', content: 'PK' },
      { name: 'mod2.zip', content: 'PK' },
    ])
    fs.writeFileSync(path.join(examplesDir, '合集包.zip'), aggZip)

    // Deliverables acceptance note for Alice -> Ada
    fs.writeFileSync(path.join(acceptedDir, 'Alice替换艾达_定稿说明.md'), '# accepted\n')

    const index = scanExamples({ game: 're6', examplesDir, acceptedDir, dataDir: tmp })
    assert.equal(index.modelRecords.length, 1)
    assert.equal(index.modelRecords[0].target, 'ada')
    assert.equal(index.modelRecords[0].accepted, true)
    assert.equal(index.modelRecords[0].complete, true)
    assert.equal(index.skipped.some((s) => s.kind === 'aggregate'), true)
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('Registry, Verifier (RE6 + RE4R conflict), and full tool plan flow work end-to-end', async () => {
  const tmp = makeTempDir('mod-e2e-')
  try {
    // Prepare synthetic PMX model folder with one texture present and one missing
    const modelDir = path.join(tmp, 'src_model')
    fs.mkdirSync(path.join(modelDir, 'tex'), { recursive: true })
    fs.writeFileSync(path.join(modelDir, 'Hero.pmx'), buildSyntheticPmx({ armDropY: -1.0 }))
    fs.writeFileSync(path.join(modelDir, 'tex', 'body.png'), 'PNG')

    // Prepare synthetic RE6 Ada master ZIP
    const adaArcs = [
      'uPl06AdaA.arc', 'uPl06HeadAdaA.arc', 'uPl06HandLeftAdaA.arc', 'uPl06HandRightAdaA.arc', 'uPl06AcHeadAdaA.arc',
      'uPlTex0600_0.arc', 'uPlTex0600_1.arc', 'uPlTex0600_2.arc', 'MenuAda.arc',
    ]
    const masterZipPath = path.join(tmp, 'AdaMaster.zip')
    fs.writeFileSync(masterZipPath, buildZip([
      { name: 'AdaMaster/modinfo.ini', content: 'name=Ada Master\nversion=1.0.0\n' },
      ...adaArcs.map((a) => ({ name: `AdaMaster/${a}`, content: 'ARC' })),
      { name: 'AdaMaster/m_atlas.tex', content: 'TEX' },
      { name: 'AdaMaster/m_flat.tex', content: 'TEX' },
    ]))

    // 1. Before registering master, RE6 plan should report blocked (missing master)
    const blockedPlan = await runRe6Tool({ action: 'plan', source: modelDir, target: '艾达', dryRun: true }, { config: { dataDir: tmp } })
    assert.equal(blockedPlan.ok, true)
    assert.ok(blockedPlan.blockedReasons.length > 0)

    // 2. Register master -> now RE6 plan succeeds and exports bone map JSON preset
    const reg = await runModTool({ action: 'register_master', game: 're6', target: 'ada', master: masterZipPath }, { config: { dataDir: tmp } })
    assert.equal(reg.ok, true)
    assert.equal(listRegisteredMasters(tmp, { game: 're6', target: 'ada' }).length, 1)

    const readyPlan = await runModTool({
      action: 'plan', game: 're6', source: modelDir, target: '艾达', writePreset: true,
    }, { config: { dataDir: tmp } })
    assert.equal(readyPlan.ok, true)
    assert.equal(readyPlan.status, '待确认合同')
    assert.ok(fs.existsSync(readyPlan.planPath))
    assert.ok(fs.existsSync(readyPlan.presetPath))
    const planText = fs.readFileSync(readyPlan.planPath, 'utf8')
    assert.match(planText, /missing_glass\.png/)
    assert.match(planText, /A-pose/)

    // 3. RE6 verify against master passes cleanly
    const verRe6 = await runModTool({ action: 'verify', game: 're6', candidate: masterZipPath, target: 'ada', master: masterZipPath }, { config: { dataDir: tmp } })
    assert.equal(verRe6.ok, true)
    assert.equal(verRe6.passed, true)

    // 4. RE4R plan does NOT require a community master
    const re4rPlan = await runModTool({ action: 'plan', game: 're4r', source: modelDir, target: '里昂', dryRun: true }, { config: { dataDir: tmp } })
    assert.equal(re4rPlan.ok, true)
    assert.equal(re4rPlan.status, '待确认合同')

    // 5. RE4R verify with installed.ini detects mutual-exclusion conflict
    const re4rZip = path.join(tmp, 'NewLeon.zip')
    fs.writeFileSync(re4rZip, buildZip([
      { name: 'NewLeon/modinfo.ini', content: 'name=NewLeon\nversion=1.0\n' },
      { name: 'NewLeon/natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mesh.221108797', content: 'MESH' },
      { name: 'NewLeon (Addon)/modinfo.ini', content: 'name=NewLeon Addon\naddonfor=NewLeon\n' },
      { name: 'NewLeon (Addon)/reframework/autorun/new_leon.lua', content: '-- lua' },
    ]))
    const installedIni = path.join(tmp, 'installed.ini')
    fs.writeFileSync(installedIni, '[OldLeon]\ninstalltype=invalidate\nfile=natives/STM/_Chainsaw/Character/ch/cha0/cha000/00/cha000_00.mesh.221108797\n')
    const verRe4r = verifyPackage({ candidatePath: re4rZip, game: 'auto', installedIniPath: installedIni, dataDir: tmp })
    assert.equal(verRe4r.game, 're4r')
    assert.equal(verRe4r.target, 'leon')
    assert.equal(verRe4r.details.conflicts.length, 1)
    assert.equal(verRe4r.details.conflicts[0].section, 'OldLeon')
    assert.equal(parseFluffyInstalledIni(installedIni).sections.length, 1)
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('MCP stdio server exposes mod_assistant + re6_mod and returns structuredContent', () => {
  const requests = [
    JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18' } }),
    JSON.stringify({ jsonrpc: '2.0', id: 2, method: 'tools/list', params: {} }),
    JSON.stringify({ jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name: 'mod_assistant', arguments: { action: 'masters' } } }),
  ].join('\n') + '\n'

  const proc = spawnSync(process.execPath, [path.join(REPO_ROOT, 'mcp-server.mjs')], {
    input: requests,
    encoding: 'utf8',
    env: { ...process.env, MOD_ASSISTANT_DATA_DIR: path.join(REPO_ROOT, 'sandbox', 'data') },
  })
  assert.equal(proc.status, 0, proc.stderr)
  const responses = proc.stdout.trim().split(/\r?\n/).map((line) => JSON.parse(line))
  assert.equal(responses.length, 3)
  assert.equal(responses[0].result.protocolVersion, '2025-06-18')
  const toolNames = responses[1].result.tools.map((t) => t.name)
  assert.deepEqual(toolNames, ['mod_assistant', 're6_mod'])
  assert.equal(responses[2].result.isError, false)
  assert.ok(responses[2].result.structuredContent)
  assert.ok(Array.isArray(responses[2].result.structuredContent.profiles))
})

test('Real-world local assets smoke test (skipped automatically if paths absent)', () => {
  const warfarinPmx = 'D:\\re6test\\warfarin\\extracted\\Warfarin\\Warfarin.pmx'
  const re6SherryZip = path.join(os.homedir(), 'RE6ModAssistant', 'examples', '新收集', '希丽雅替换雪莉 (1).zip')
  const re4rShuZip = 'D:\\Games\\生化危机mod\\Games\\RE4R\\Mods\\Shu-Arknights_v1.0.zip'
  const re4rRar = 'D:\\Games\\生化危机mod\\Games\\RE4R\\Mods\\Timeless Nascence - Classic and Aentro v1.8.0.rar'
  const re4rIni = 'D:\\Games\\生化危机mod\\Games\\RE4R\\installed.ini'

  if (fs.existsSync(warfarinPmx)) {
    const out = execFileSync(process.execPath, [
      path.join(REPO_ROOT, 'cli.mjs'), 'inspect', '--source', warfarinPmx, '--game', 're6', '--json',
      '--data-dir', path.join(REPO_ROOT, 'sandbox', 'data'),
    ], { encoding: 'utf8' })
    const parsed = JSON.parse(out)
    assert.equal(parsed.ok, true)
    assert.equal(parsed.model.stats.pose.detected, 'A-pose')
    assert.equal(parsed.skeletonSummary.coverage.requiredTargetsMissing.length, 0)
  }

  if (fs.existsSync(re6SherryZip)) {
    const res = verifyPackage({ candidatePath: re6SherryZip, game: 'auto', target: '雪莉' })
    assert.equal(res.game, 're6')
    assert.equal(res.target, 'sherry')
    assert.equal(res.passed, true)
  }

  if (fs.existsSync(re4rShuZip)) {
    const res = verifyPackage({ candidatePath: re4rShuZip, game: 'auto', installedIniPath: fs.existsSync(re4rIni) ? re4rIni : null })
    assert.equal(res.game, 're4r')
    assert.equal(res.target, 'leon')
    assert.equal(res.passed, true)
    assert.ok(res.details.componentCount >= 2)
  }

  if (fs.existsSync(re4rRar) && findSevenZip()) {
    const listed = listArchiveEntries(re4rRar)
    assert.equal(listed.backend, '7z')
    assert.ok(listed.entries.length > 100)
    const res = verifyPackage({ candidatePath: re4rRar, game: 're4r', installedIniPath: fs.existsSync(re4rIni) ? re4rIni : null })
    assert.equal(res.passed, true)
    assert.ok(res.details.conflicts.length > 0) // conflicts with currently installed Shu-Arknights on Leon cha0!
  }
})
