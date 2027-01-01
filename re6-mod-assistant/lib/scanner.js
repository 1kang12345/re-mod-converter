/**
 * Multi-game tolerant example & mod package scanner.
 *
 * Improvements over v1:
 *  - Works with any GameProfile (re6, re4r, or custom JSON profiles).
 *  - Never skips top-level single-mod archives; instead classifies aggregate
 *    bundles by inspecting archive contents (e.g., nested archives).
 *  - Supports .zip (built-in) and .rar/.7z (via optional 7-Zip fallback).
 *  - Recognizes both Chinese and English voice folders (`语音` / `voices` / `voice`)
 *    as well as voice archives.
 *  - Links scanned deliverables/acceptance evidence back into model records
 *    instead of relying on hardcoded personal source lists.
 *  - Parses Fluffy multi-component packages (main mod + addonfor addons).
 */
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { listArchiveEntries, readArchiveEntry, basenameOfZipPath } from './archive.js'
import { getProfile, detectGameFromEntries } from './profiles/index.js'

export const INDEX_VERSION = 2

const ARCHIVE_EXT = /\.(zip|rar|7z)$/iu
const AUDIO_EXT = /\.(wav|mp3|flac|ogg|m4a|aac)$/iu
const VOICE_DIR_NAMES = new Set(['语音', 'voice', 'voices'])
const ASSET_POOL_DIR_NAMES = new Set(['sucai', 'sources', 'source_assets', 'raw'])
const NON_RUNTIME_FILE = /(?:^|\/)(?:modinfo\.ini|readme[^/]*|changelog[^/]*|license[^/]*|.*\.(?:txt|md|jpg|jpeg|png|webp|gif|bmp|url|lnk))$/iu

export function normalizeMatch(value) {
  return String(value ?? '').normalize('NFKC').toLowerCase().replace(/[\s_\-·•.()[\]（）【】《》：:]/gu, '')
}

export function decodeTextBuffer(buffer) {
  for (const encoding of ['utf-8', 'gb18030']) {
    try {
      return new TextDecoder(encoding, { fatal: true }).decode(buffer).replace(/^\uFEFF/u, '')
    } catch {
      // try next encoding
    }
  }
  return buffer.toString('utf8').replace(/^\uFEFF/u, '')
}

export function parseModinfoText(text) {
  const result = {
    name: '',
    version: '',
    description: '',
    author: '',
    category: '',
    addonfor: '',
    screenshot: '',
    raw: String(text ?? '').slice(0, 6000),
  }
  const lines = String(text ?? '').split(/\r?\n/u)
  let firstContentLine = true
  for (const rawLine of lines) {
    const line = rawLine.trim()
    if (!line || line.startsWith('#') || line.startsWith(';')) continue
    const equal = line.indexOf('=')
    if (equal < 0) {
      if (firstContentLine) result.name = line
    } else {
      const key = line.slice(0, equal).trim().toLowerCase()
      const value = line.slice(equal + 1).trim()
      if (key === 'name' || key === 'title') result.name = value
      else if (key === 'version') result.version = value
      else if (key === 'description') result.description = value
      else if (key === 'author') result.author = value
      else if (key === 'category') result.category = value
      else if (key === 'addonfor') result.addonfor = value
      else if (key === 'screenshot') result.screenshot = value
    }
    firstContentLine = false
  }
  return result
}

export function targetDisplay(id, profileOrGame = 're6') {
  const profile = typeof profileOrGame === 'string' ? getProfile(profileOrGame) : profileOrGame
  const character = profile?.characters?.[id]
  return character ? `${character.zh}（${character.en}，${character.slot}）` : String(id ?? '')
}

function stripSourceAttributes(value) {
  let result = String(value ?? '').trim()
  result = result.replace(/^\[[^\]]+\]\s*/u, '')
  result = result.replace(/语音$/u, '')
  result = result.replace(/[_\-\s]*(自发光定版|自发光|定稿|定版|候选|candidate|全章节MOD|MOD)$/iu, '')
  result = result.replace(/(形态\s*\d*)$/u, '')
  return result.trim()
}

export function parseSourceName(name, target, profileOrGame = 're6') {
  let base = String(name ?? '').replace(/\.(zip|rar|7z|pmx)$/iu, '').replace(/语音$/u, '').trim()
  if (base.includes('替换')) {
    return stripSourceAttributes(base.slice(0, base.indexOf('替换')))
  }
  const engDir = base.match(/^(.+?)\s+(?:to|for|over|as|replaces?|into|onto)\s+/iu)
  if (engDir && engDir[1].trim()) {
    return stripSourceAttributes(engDir[1].trim())
  }
  base = base.replace(/^\[[^\]]+\]\s*/u, '')
  const profile = typeof profileOrGame === 'string' ? getProfile(profileOrGame) : profileOrGame
  const character = target ? profile?.characters?.[target] : null
  if (character) {
    const aliases = [...(character.aliases || [])].sort((a, b) => b.length - a.length)
    for (const alias of aliases) {
      const escaped = alias.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
      const isAscii = /^[\x00-\x7f]+$/.test(alias)
      base = isAscii
        ? base.replace(new RegExp(`(^|[^a-zA-Z0-9])${escaped}(?=([^a-zA-Z0-9]|$))`, 'ig'), '$1')
        : base.replaceAll(alias, '')
      base = base.replace(/(^|[_\-\s])(自发光|定稿|定版|候选|candidate|MOD|全章节MOD|官方)(?=[_\-\s]|$)/giu, '')
      base = base.replace(/[_\-\s]+$/u, '').replace(/^[_\-\s]+/u, '')
      base = base.replace(/__+/g, '_')
    }
  }
  const cleaned = stripSourceAttributes(base).replace(/[_\-\s]+$/u, '').replace(/^[_\-\s]+/u, '')
  return cleaned || (base || '未知')
}

export function walkFiles(root, options = {}) {
  const result = []
  const maxDepth = options.maxDepth ?? 10
  const visit = (directory, depth) => {
    if (depth > maxDepth) return
    let entries
    try {
      entries = fs.readdirSync(directory, { withFileTypes: true })
    } catch {
      return
    }
    entries.sort((a, b) => a.name.localeCompare(b.name))
    for (const entry of entries) {
      const absolute = path.join(directory, entry.name)
      if (entry.isDirectory()) visit(absolute, depth + 1)
      else if (entry.isFile()) result.push(absolute)
    }
  }
  visit(root, 0)
  return result
}

function fingerprintDirectory(root) {
  if (!root || !fs.existsSync(root)) return `${root}:missing`
  const stat = fs.statSync(root)
  if (!stat.isDirectory()) return `${root}:${stat.size}:${stat.mtimeMs}`
  const parts = []
  const visit = (directory, depth) => {
    let entries
    try {
      entries = fs.readdirSync(directory, { withFileTypes: true })
    } catch {
      return
    }
    entries.sort((a, b) => a.name.localeCompare(b.name))
    for (const entry of entries) {
      const absolute = path.join(directory, entry.name)
      const rel = path.relative(root, absolute)
      if (entry.isDirectory()) {
        parts.push(`d:${rel}`)
        if (depth < 8) visit(absolute, depth + 1)
      } else if (entry.isFile()) {
        try {
          const child = fs.statSync(absolute)
          parts.push(`f:${rel}:${child.size}:${Math.round(child.mtimeMs)}`)
        } catch {
          parts.push(`f:${rel}:unreadable`)
        }
      }
    }
  }
  visit(root, 0)
  return crypto.createHash('sha1').update(parts.join('\n')).digest('hex')
}

export function computeFingerprint({ game = 're6', examplesDir, acceptedDir }) {
  return crypto.createHash('sha1')
    .update(`v:${INDEX_VERSION}\ngame:${game}\nexamples:${fingerprintDirectory(examplesDir)}\naccepted:${fingerprintDirectory(acceptedDir)}`)
    .digest('hex')
}

function extractVersion(name, modinfo) {
  const fromName = String(name ?? '').match(/(?:v|ver\.?|版本\s*)(\d+(?:\.\d+)*[a-z]?)/iu)
  if (fromName) return `v${fromName[1]}`
  const raw = String(modinfo?.version ?? '').trim()
  if (!raw) return ''
  const fromInfo = raw.match(/(?:v|ver\.?)?(\d+(?:\.\d+)*[a-z]?)/iu)
  return fromInfo ? `v${fromInfo[1]}` : raw
}

function extractModinfoComponents(filePath, files, sevenZipPath, warnings, rel) {
  const modinfoEntries = files.filter((entry) => basenameOfZipPath(entry.name).toLowerCase() === 'modinfo.ini')
  const components = []
  for (const modinfoEntry of modinfoEntries) {
    if (modinfoEntry.size > 1_000_000) continue
    let parsed = null
    try {
      const buf = readArchiveEntry(filePath, modinfoEntry, { maxBytes: 1_000_000, sevenZipPath })
      parsed = parseModinfoText(decodeTextBuffer(buf))
    } catch (error) {
      warnings.push(`${rel}: 读取 ${modinfoEntry.name} 失败：${error instanceof Error ? error.message : String(error)}`)
      continue
    }
    const slash = modinfoEntry.name.lastIndexOf('/')
    const dir = slash >= 0 ? modinfoEntry.name.slice(0, slash) : ''
    const prefix = dir ? `${dir}/` : ''
    const ownedFiles = files
      .filter((entry) => (prefix ? entry.name.startsWith(prefix) : true))
      .map((entry) => (prefix ? entry.name.slice(prefix.length) : entry.name))
    const runtimeFiles = ownedFiles.filter((relFile) => relFile && !NON_RUNTIME_FILE.test(relFile))
    components.push({
      dir,
      modinfoPath: modinfoEntry.name,
      name: parsed.name || (dir ? basenameOfZipPath(dir) : path.basename(filePath, path.extname(filePath))),
      version: parsed.version,
      author: parsed.author,
      category: parsed.category,
      description: parsed.description.slice(0, 280),
      addonfor: parsed.addonfor,
      isAddon: Boolean(parsed.addonfor),
      fileCount: ownedFiles.length,
      runtimeFiles,
    })
  }
  return components
}

function matchEvidenceForRecord(record, evidenceList) {
  if (!Array.isArray(evidenceList) || evidenceList.length === 0) return null
  const recNameNorm = normalizeMatch(record.name)
  const recSourceNorm = normalizeMatch(record.source)
  for (const item of evidenceList) {
    if (record.target && item.target && item.target !== record.target) continue
    const evSourceNorm = normalizeMatch(item.source)
    const evFileNorm = normalizeMatch(item.file)
    if (evSourceNorm && (recSourceNorm === evSourceNorm || recNameNorm.includes(evSourceNorm))) return item
    if (recSourceNorm && recSourceNorm.length >= 2 && evFileNorm.includes(recSourceNorm)) return item
  }
  return null
}

function evaluateReleaseStatus({ profile, target, name, folderName, modinfo, arcCount, matchedEvidence, hasRuntimeFiles }) {
  const character = target ? profile.characters?.[target] : null
  const nameAndInfo = `${name} ${modinfo?.name ?? ''} ${folderName ?? ''} ${modinfo?.version ?? ''} ${modinfo?.description ?? ''}`
  const infoHasCandidate = /候选|candidate|尚未.*实机|待.*实机|wip|beta/iu.test(nameAndInfo)
  const infoHasFinal = /定稿|定版|final|release/iu.test(nameAndInfo)

  let accepted = false
  let status = '样例/未标注验收状态'
  let evidence = ''

  if (matchedEvidence) {
    accepted = true
    status = '已验收（匹配 deliverables 验收记录）'
    evidence = `匹配验收记录：${matchedEvidence.file}`
  } else if (infoHasFinal && !infoHasCandidate) {
    accepted = true
    status = '定稿/定版（名称或 modinfo 标注）'
    evidence = '名称或 modinfo.ini 标注定稿/定版'
  } else if (infoHasCandidate) {
    status = '候选/待实机'
  }

  let complete = true
  if (profile.id === 're6' && character?.pack?.arcCount) {
    complete = arcCount >= character.pack.arcCount
    if (!complete) status = '非完整/研究件'
  } else if (profile.id === 're4r') {
    complete = hasRuntimeFiles
    if (!complete) status = '缺少运行时文件（natives/reframework）'
  }

  return {
    accepted,
    complete,
    external: false,
    status,
    candidate: infoHasCandidate,
    evidence,
  }
}

function scanArchivePackage(filePath, rel, batch, profile, evidenceList, warnings, { sevenZipPath } = {}) {
  const ext = path.extname(filePath).toLowerCase()
  const name = path.basename(filePath, ext)
  const folderName = path.basename(path.dirname(filePath))
  let entries = []
  let archiveError = ''
  let backend = 'builtin'
  try {
    const listed = listArchiveEntries(filePath, { sevenZipPath })
    entries = listed.entries
    backend = listed.backend
  } catch (error) {
    archiveError = error instanceof Error ? error.message : String(error)
    warnings.push(`${rel}: 无法读取压缩包目录：${archiveError}`)
  }

  const files = entries.filter((entry) => !entry.isDirectory && !entry.name.endsWith('/'))
  const nestedArchives = files.filter((entry) => ARCHIVE_EXT.test(entry.name))
  const arcFiles = files.filter((entry) => entry.name.toLowerCase().endsWith('.arc'))
  const texFiles = files.filter((entry) => /\.tex(?:\.\d+)?$/iu.test(entry.name))
  const meshFiles = files.filter((entry) => /\.mesh(?:\.\d+)?$/iu.test(entry.name))
  const mdfFiles = files.filter((entry) => /\.mdf2(?:\.\d+)?$/iu.test(entry.name))
  const luaFiles = files.filter((entry) => entry.name.toLowerCase().endsWith('.lua'))
  const audioFiles = files.filter((entry) => AUDIO_EXT.test(entry.name))
  const pmxFiles = files.filter((entry) => entry.name.toLowerCase().endsWith('.pmx'))

  // Detect aggregate archive bundles (e.g. a zip containing multiple mod zips and no direct game assets).
  const hasGameAssets = arcFiles.length > 0 || meshFiles.length > 0 || mdfFiles.length > 0 || luaFiles.length > 0
  if (!archiveError && nestedArchives.length >= 2 && !hasGameAssets) {
    return { skipped: 'aggregate', reason: `包含 ${nestedArchives.length} 个嵌套压缩包，判定为聚合包` }
  }
  // Skip raw source PMX archives if they contain PMX and no game assets.
  if (!archiveError && pmxFiles.length > 0 && !hasGameAssets) {
    return { skipped: 'source_pmx', reason: '为源 PMX 素材包而非游戏成品 MOD' }
  }
  // Voice-only archive for RE6.
  if (!archiveError && profile.id === 're6' && arcFiles.length === 1 && /^uPlVoice\d{2}_veng\.arc$/iu.test(basenameOfZipPath(arcFiles[0].name))) {
    const voiceArc = basenameOfZipPath(arcFiles[0].name)
    const target = profile.inferTargetFromEntries([voiceArc]) ?? profile.detectTarget(name)
    const csvFiles = files.filter((entry) => entry.name.toLowerCase().endsWith('.csv'))
    const docFiles = files.filter((entry) => /\.(txt|md)$/iu.test(entry.name))
    return {
      voiceRecord: {
        id: `voice-archive:${rel}`,
        game: profile.id,
        kind: 'voice',
        path: filePath,
        rel,
        batch,
        name,
        source: parseSourceName(name, target, profile),
        target,
        status: '成品样例（压缩包）',
        voiceArc,
        voiceArcs: [voiceArc],
        arcCount: 1,
        fileCount: files.length,
        audioCount: audioFiles.length,
        csvCount: csvFiles.length,
        docs: docFiles.map((e) => basenameOfZipPath(e.name)).slice(0, 8),
        hasDetailedDocs: csvFiles.length >= 3 && audioFiles.length >= 3,
        bareArc: files.length === 1,
      },
    }
  }

  const detectedGame = detectGameFromEntries(files)
  // If package clearly belongs to another game profile, skip when scanning this profile.
  if (detectedGame && detectedGame !== profile.id) {
    return { skipped: 'other_game', reason: `检测到属于 ${detectedGame}` }
  }

  const components = archiveError ? [] : extractModinfoComponents(filePath, files, sevenZipPath, warnings, rel)
  const primaryComponent = components.find((c) => !c.isAddon) || components[0] || null

  const arcNames = arcFiles.map((entry) => basenameOfZipPath(entry.name))
  const texNames = texFiles.map((entry) => basenameOfZipPath(entry.name))
  const arcCount = new Set(arcNames.map((entry) => entry.toLowerCase())).size
  const texCount = new Set(texNames.map((entry) => entry.toLowerCase())).size
  const duplicateArcs = arcNames.length - arcCount
  const duplicateTex = texNames.length - texCount

  const targetFromEntries = profile.inferTargetFromEntries(files)
  const target = targetFromEntries
    ?? profile.detectTarget(primaryComponent?.name || '')
    ?? profile.detectTarget(name)
    ?? profile.detectTarget(folderName)
  const source = parseSourceName(primaryComponent?.name || name, target, profile)

  const docFiles = files.map((entry) => basenameOfZipPath(entry.name)).filter((entry) => /\.(txt|md)$/iu.test(entry))
  const topDirs = [...new Set(files.map((entry) => entry.name.split('/')[0]))]
  const nestedNativePC = files.some((entry) => /\/nativepc\//iu.test(`/${entry.name}`))
  const hasNativesStm = files.some((entry) => /\/natives\/stm\//iu.test(`/${entry.name}`))
  const hasReframework = files.some((entry) => /\/reframework\//iu.test(`/${entry.name}`))

  const provisional = { name, source, target }
  const matchedEvidence = matchEvidenceForRecord(provisional, evidenceList)
  const release = evaluateReleaseStatus({
    profile,
    target,
    name,
    folderName,
    modinfo: primaryComponent,
    arcCount,
    matchedEvidence,
    hasRuntimeFiles: hasNativesStm || hasReframework || arcFiles.length > 0,
  })
  const version = extractVersion(name, primaryComponent)

  return {
    modelRecord: {
      id: `model:${profile.id}:${rel}`,
      game: profile.id,
      kind: 'model',
      path: filePath,
      rel,
      batch,
      format: ext.slice(1),
      backend,
      name,
      displayName: primaryComponent?.name || name,
      source,
      target,
      version,
      status: release.status,
      accepted: release.accepted,
      complete: release.complete,
      external: release.external,
      candidate: release.candidate,
      evidence: release.evidence,
      arcCount,
      texCount,
      meshCount: meshFiles.length,
      mdfCount: mdfFiles.length,
      luaCount: luaFiles.length,
      duplicateArcs,
      duplicateTex,
      docCount: docFiles.length,
      docs: docFiles.slice(0, 8),
      hasModinfo: components.length > 0,
      modinfoName: primaryComponent?.name ?? '',
      author: primaryComponent?.author ?? '',
      description: primaryComponent?.description ?? '',
      components: components.map((c) => ({
        dir: c.dir,
        name: c.name,
        version: c.version,
        addonfor: c.addonfor,
        isAddon: c.isAddon,
        fileCount: c.fileCount,
        runtimeFileCount: c.runtimeFiles.length,
      })),
      topDirs,
      topLevelArcs: !nestedNativePC,
      nestedNativePC,
      hasNativesStm,
      hasReframework,
      fileCount: files.length,
      error: archiveError,
    },
  }
}

function scanVoiceFolders(examplesDir, profile, warnings) {
  const records = []
  const legacy = []
  if (profile.id !== 're6' || !examplesDir || !fs.existsSync(examplesDir)) return { records, legacy }

  const rootEntries = fs.readdirSync(examplesDir, { withFileTypes: true })
  const voiceRoots = rootEntries
    .filter((entry) => entry.isDirectory() && VOICE_DIR_NAMES.has(entry.name.toLowerCase()))
    .map((entry) => path.join(examplesDir, entry.name))

  for (const voiceRoot of voiceRoots) {
    const directories = fs.readdirSync(voiceRoot, { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .sort((a, b) => a.name.localeCompare(b.name))

    for (const dir of directories) {
      const folderPath = path.join(voiceRoot, dir.name)
      const files = walkFiles(folderPath, { maxDepth: 4 })
      const rel = path.relative(examplesDir, folderPath)
      const arcNames = files.map((file) => path.basename(file)).filter((name) => name.toLowerCase().endsWith('.arc'))
      const voiceArcs = [...new Set(arcNames.filter((name) => /^uPlVoice\d{2}_veng\.arc$/iu.test(name)))].sort()
      const modelArcs = arcNames.filter((name) => /^uPl0\d/iu.test(name))
      const audioFiles = files.filter((file) => AUDIO_EXT.test(file))
      const csvFiles = files.map((file) => path.basename(file)).filter((name) => name.toLowerCase().endsWith('.csv'))
      const readmes = files.map((file) => path.basename(file)).filter((name) => /\.(txt|md)$/iu.test(name))

      // Detect mixed legacy bundles structurally (multi voice ARCs + model ARCs), never by hardcoded folder name!
      if (voiceArcs.length > 1 && modelArcs.length > 0) {
        legacy.push({
          id: `voice-legacy:${rel}`,
          game: profile.id,
          kind: 'voice-legacy',
          path: folderPath,
          rel,
          batch: path.basename(voiceRoot),
          name: dir.name,
          source: parseSourceName(dir.name, null, profile),
          target: null,
          status: '混合套件（模型+多角色语音，非单一语音母版）',
          arcCount: arcNames.length,
          voiceArcs,
          fileCount: files.length,
          notes: `同时包含 ${modelArcs.length} 个模型 ARC 与 ${voiceArcs.length} 个语音 ARC，不作为单一语音母版。`,
        })
        continue
      }

      const target = voiceArcs.length === 1
        ? profile.inferTargetFromEntries([voiceArcs[0]])
        : (profile.detectTarget(dir.name) ?? profile.inferTargetFromEntries(voiceArcs))
      const voiceArc = voiceArcs[0] ?? ''
      const source = parseSourceName(dir.name, target, profile)
      const status = voiceArcs.length === 1 ? '成品样例' : '结构待核对'
      if (voiceArcs.length !== 1) warnings.push(`${rel}: 发现 ${voiceArcs.length} 个 uPlVoiceXX_veng.arc，期望 1 个`)
      const expectedArc = target ? profile.characters?.[target]?.voice?.arc : null
      if (expectedArc && voiceArc && voiceArc.toLowerCase() !== expectedArc.toLowerCase()) {
        warnings.push(`${rel}: 语音 ARC ${voiceArc} 与目标 ${target} 的标准槽位 ${expectedArc} 不一致`)
      }
      records.push({
        id: `voice:${rel}`,
        game: profile.id,
        kind: 'voice',
        path: folderPath,
        rel,
        batch: path.basename(voiceRoot),
        name: dir.name,
        source,
        target,
        status,
        voiceArc,
        voiceArcs,
        arcCount: new Set(arcNames).size,
        fileCount: files.length,
        audioCount: audioFiles.length,
        csvCount: csvFiles.length,
        docs: readmes.slice(0, 8),
        hasDetailedDocs: csvFiles.length >= 3 && audioFiles.length >= 3,
        bareArc: files.length === 1 && voiceArcs.length === 1,
      })
    }
  }
  return { records, legacy }
}

function scanAcceptedEvidence(acceptedDir, profile, warnings) {
  const evidence = []
  if (!acceptedDir || !fs.existsSync(acceptedDir)) return evidence
  let entries
  try {
    entries = fs.readdirSync(acceptedDir, { withFileTypes: true })
  } catch (error) {
    warnings.push(`无法读取已验收目录 ${acceptedDir}: ${error instanceof Error ? error.message : String(error)}`)
    return evidence
  }
  for (const entry of entries) {
    if (!entry.isFile()) continue
    const name = entry.name
    if (!/\.(md|txt|zip|rar|7z|json)$/iu.test(name)) continue
    if (!/(定稿|定版|accepted|verified|final)/iu.test(name)) continue
    const target = profile.detectTarget(name)
    let outside = name
    const marker = name.search(/(定稿说明|定版说明|定版_说明|定稿_说明|定稿|定版|accepted|verified|final)/iu)
    if (marker > 0) outside = name.slice(0, marker)
    const source = parseSourceName(outside, target, profile)
    evidence.push({
      file: name,
      path: path.join(acceptedDir, name),
      target,
      source,
      type: path.extname(name).toLowerCase().slice(1),
    })
  }
  return evidence.sort((a, b) => a.file.localeCompare(b.file))
}

function countSourceAssets(examplesDir) {
  if (!examplesDir || !fs.existsSync(examplesDir)) return { archiveCount: 0, examples: [] }
  let total = 0
  const samples = []
  for (const entry of fs.readdirSync(examplesDir, { withFileTypes: true })) {
    if (!entry.isDirectory() || !ASSET_POOL_DIR_NAMES.has(entry.name.toLowerCase())) continue
    const files = walkFiles(path.join(examplesDir, entry.name), { maxDepth: 5 })
    const archives = files.filter((file) => ARCHIVE_EXT.test(file))
    total += archives.length
    for (const file of archives) {
      if (samples.length < 6) samples.push(path.basename(file))
    }
  }
  return { archiveCount: total, examples: samples }
}

export function scanExamples({ game = 're6', profile: explicitProfile, examplesDir, acceptedDir, dataDir, sevenZipPath } = {}) {
  const profile = explicitProfile || getProfile(game, dataDir)
  const warnings = []
  const modelRecords = []
  const voiceRecordsFromArchives = []
  const skipped = []

  const examplesExist = Boolean(examplesDir) && fs.existsSync(examplesDir)
  if (!examplesExist) {
    warnings.push(`案例目录不存在：${examplesDir}（未扫描到样例；内置 ${profile.zhName} 槽位与路线规则仍可使用）`)
  }

  const evidence = scanAcceptedEvidence(acceptedDir, profile, warnings)
  const allFiles = examplesExist ? walkFiles(examplesDir, { maxDepth: 7 }) : []

  for (const filePath of allFiles) {
    if (!ARCHIVE_EXT.test(filePath)) continue
    const rel = path.relative(examplesDir, filePath)
    const parts = rel.split(path.sep)
    const topLower = parts[0].toLowerCase()
    if (parts.length > 1 && ASSET_POOL_DIR_NAMES.has(topLower)) continue
    const batch = parts.length === 1 ? '(根目录)' : parts[0]
    try {
      const outcome = scanArchivePackage(filePath, rel, batch, profile, evidence, warnings, { sevenZipPath })
      if (outcome.modelRecord) modelRecords.push(outcome.modelRecord)
      else if (outcome.voiceRecord) voiceRecordsFromArchives.push(outcome.voiceRecord)
      else if (outcome.skipped) skipped.push({ rel, kind: outcome.skipped, reason: outcome.reason })
    } catch (error) {
      warnings.push(`${rel}: 扫描异常：${error instanceof Error ? error.message : String(error)}`)
    }
  }

  const voice = examplesExist ? scanVoiceFolders(examplesDir, profile, warnings) : { records: [], legacy: [] }
  const voiceRecords = [...voice.records, ...voiceRecordsFromArchives].sort((a, b) => a.name.localeCompare(b.name))
  const sortedModels = modelRecords.sort((a, b) => (a.batch.localeCompare(b.batch) || a.name.localeCompare(b.name)))
  const fingerprint = computeFingerprint({ game: profile.id, examplesDir, acceptedDir })

  const summary = {
    game: profile.id,
    modelZipCount: sortedModels.length,
    modelAcceptedCount: sortedModels.filter((item) => item.accepted).length,
    modelCandidateCount: sortedModels.filter((item) => item.candidate).length,
    modelIncompleteCount: sortedModels.filter((item) => !item.complete).length,
    voiceModCount: voiceRecords.length,
    voiceDetailedDocsCount: voiceRecords.filter((item) => item.hasDetailedDocs).length,
    voiceLegacyCount: voice.legacy.length,
    acceptedEvidenceCount: evidence.length,
    skippedCount: skipped.length,
    targetModelCounts: Object.fromEntries(profile.characterOrder.map((id) => [id, sortedModels.filter((item) => item.target === id).length])),
    targetVoiceCounts: Object.fromEntries(profile.characterOrder.map((id) => [id, voiceRecords.filter((item) => item.target === id).length])),
    sourceAssets: examplesExist ? countSourceAssets(examplesDir) : { archiveCount: 0, examples: [] },
  }

  return {
    version: INDEX_VERSION,
    game: profile.id,
    scannedAt: new Date().toISOString(),
    fingerprint,
    examplesDir,
    acceptedDir,
    modelRecords: sortedModels,
    voiceRecords,
    voiceLegacy: voice.legacy,
    evidence,
    skipped,
    summary,
    warnings,
  }
}

export async function loadIndex({ game = 're6', profile: explicitProfile, examplesDir, acceptedDir, cacheDir, dataDir, sevenZipPath, refresh = false } = {}) {
  const profile = explicitProfile || getProfile(game, dataDir)
  const fingerprint = computeFingerprint({ game: profile.id, examplesDir, acceptedDir })
  const cacheFile = path.join(cacheDir, `index-${profile.id}-v${INDEX_VERSION}.json`)
  if (!refresh) {
    try {
      const cached = JSON.parse(fs.readFileSync(cacheFile, 'utf8'))
      if (cached?.version === INDEX_VERSION && cached.game === profile.id && cached.fingerprint === fingerprint) {
        return { index: cached, cache: 'hit' }
      }
    } catch {
      // cache miss
    }
  }
  const index = scanExamples({ game: profile.id, profile, examplesDir, acceptedDir, dataDir, sevenZipPath })
  try {
    fs.mkdirSync(cacheDir, { recursive: true })
    const temporary = `${cacheFile}.${process.pid}.tmp`
    fs.writeFileSync(temporary, JSON.stringify(index), 'utf8')
    fs.renameSync(temporary, cacheFile)
  } catch {
    // non-blocking cache write
  }
  return { index, cache: refresh ? 'refreshed' : 'miss' }
}

export function modelRecordsFor(index, target) {
  return (index?.modelRecords || []).filter((record) => !target || record.target === target)
}

export function voiceRecordsFor(index, target) {
  return (index?.voiceRecords || []).filter((record) => !target || record.target === target)
}
