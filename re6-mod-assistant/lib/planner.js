/**
 * Multi-game source inspector and deterministic Markdown plan generator.
 *
 * Key upgrades over v1:
 *  - Works across any GameProfile (re6, re4r, custom JSON profiles) and selectable pipelines.
 *  - Supports .pmx, folders, .zip, .rar, .7z (via archive.js + optional 7z fallback).
 *  - Deep PMX inspection: pose angle, bounds, weight distribution, exact per-material
 *    double-sided vertex risk (>65,535), translucent/overlay classification, missing textures,
 *    and X->Y semantic skeleton pre-mapping via bone-mapper.js.
 *  - Deep WAV header & category inspection for voice sources.
 *  - Dynamic master resolution: explicit --master > masters.json registry > local scanned examples.
 *  - Non-mutating `inspectSource()` API and multi-blocker status reporting.
 */
import fs from 'node:fs'
import path from 'node:path'
import { listArchiveEntries, readArchiveEntry, basenameOfZipPath } from './archive.js'
import { parsePmxBuffer, parsePmxFile } from './pmx.js'
import { mapSkeleton, generateMappingPresetJson } from './bone-mapper.js'
import { parseWavFile, parseWavHeader, inspectAudioCatalog } from './wav.js'
import { getProfile, resolveGameDir } from './profiles/index.js'
import { resolveMaster } from './registry.js'
import { parseSourceName, targetDisplay, walkFiles } from './scanner.js'

const NUMBER = new Intl.NumberFormat('en-US')
const AUDIO_PATTERN = /\.(wav|mp3|flac|ogg|m4a|aac)$/iu
const ARCHIVE_PATTERN = /\.(zip|rar|7z)$/iu
const NON_MAIN_PMX = /(^|[_\-\s])(weapon|武器|法杖|剑|刀|枪|麦克风|翅膀|伞|忆灵|小伊卡|凳子|人偶|显示屏|道具|部件|配件|形态\s*2)(?=[_\-\s.]|$)/iu
const MAX_SUMMARY_CHARS = 2800

export const REPORT_FILENAME = 'MOD_经验总览.md'

export class PlanInputError extends Error {
  constructor(message) {
    super(message)
    this.name = 'PlanInputError'
  }
}

function displayPath(value) {
  return path.resolve(value)
}

function fmt(value) {
  return typeof value === 'number' && Number.isFinite(value) ? NUMBER.format(value) : String(value)
}

function pct(ratio) {
  if (typeof ratio !== 'number' || !Number.isFinite(ratio)) return '0.0%'
  return `${(ratio * 100).toFixed(1)}%`
}

function containerLabel(container) {
  return {
    file: '单个 PMX', zip: 'ZIP 压缩包', directory: '模型目录', rar: 'RAR 压缩包', '7z': '7z 压缩包',
  }[container] ?? container
}

export function formatDate(date = new Date()) {
  const pad = (value) => String(value).padStart(2, '0')
  return `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}-${pad(date.getHours())}${pad(date.getMinutes())}${pad(date.getSeconds())}`
}

export function sanitizeFilePart(value) {
  return String(value)
    .replace(/[<>:"/\\|?*\x00-\x1f]/gu, '_')
    .replace(/\s+/gu, ' ')
    .replace(/[. ]+$/gu, '')
    .trim()
    .slice(0, 48) || 'source'
}

function rankPmxCandidate(name, size) {
  return {
    isAccessory: NON_MAIN_PMX.test(path.basename(name)) ? 1 : 0,
    negSize: -Number(size || 0),
    name: String(name || ''),
  }
}

function compareRanked(a, b) {
  if (a.rank.isAccessory !== b.rank.isAccessory) return a.rank.isAccessory - b.rank.isAccessory
  if (a.rank.negSize !== b.rank.negSize) return a.rank.negSize - b.rank.negSize
  return a.rank.name.localeCompare(b.rank.name)
}

function checkMissingTextures(textures, pmxRelDir, availablePathsLowerSet, availableBasenamesLowerSet) {
  const missing = []
  const resolved = []
  for (const rawTex of textures || []) {
    if (!rawTex) continue
    const normalized = rawTex.replaceAll('\\', '/').replace(/^\.\//u, '')
    const joined = pmxRelDir ? `${pmxRelDir}/${normalized}` : normalized
    const joinedNorm = path.posix.normalize(joined).toLowerCase()
    const baseLower = basenameOfZipPath(normalized).toLowerCase()
    if (availablePathsLowerSet.has(joinedNorm) || availablePathsLowerSet.has(normalized.toLowerCase()) || availableBasenamesLowerSet.has(baseLower)) {
      resolved.push(rawTex)
    } else {
      missing.push(rawTex)
    }
  }
  return {
    total: (textures || []).length,
    resolvedCount: resolved.length,
    missing,
  }
}

export function inspectModelSource(sourcePath, { sevenZipPath } = {}) {
  const resolved = path.resolve(sourcePath)
  if (!fs.existsSync(resolved)) throw new PlanInputError(`模型路径不存在：${resolved}`)
  const stat = fs.statSync(resolved)

  if (stat.isFile()) {
    const extension = path.extname(resolved).toLowerCase()
    if (extension === '.pmx') {
      const candidate = { label: path.basename(resolved), size: stat.size, path: resolved, rank: rankPmxCandidate(path.basename(resolved), stat.size) }
      try {
        candidate.stats = parsePmxFile(resolved)
        const dir = path.dirname(resolved)
        const siblingFiles = walkFiles(dir, { maxDepth: 4 }).map((abs) => path.relative(dir, abs).replaceAll('\\', '/'))
        const pathSet = new Set(siblingFiles.map((f) => f.toLowerCase()))
        const baseSet = new Set(siblingFiles.map((f) => basenameOfZipPath(f).toLowerCase()))
        candidate.textureCheck = checkMissingTextures(candidate.stats.textures, '', pathSet, baseSet)
      } catch (error) {
        candidate.parseError = error instanceof Error ? error.message : String(error)
      }
      return { container: 'file', backend: 'fs', source: resolved, candidates: [candidate], selected: candidate, warning: '' }
    }

    if (ARCHIVE_PATTERN.test(extension)) {
      let listing
      try {
        listing = listArchiveEntries(resolved, { sevenZipPath })
      } catch (error) {
        if (error?.code === 'SEVEN_ZIP_MISSING') {
          return {
            container: extension.slice(1),
            backend: 'none',
            source: resolved,
            candidates: [],
            selected: null,
            warning: error.message,
          }
        }
        throw new PlanInputError(`无法读取模型压缩包：${error instanceof Error ? error.message : String(error)}`)
      }
      const files = listing.entries.filter((entry) => !entry.isDirectory && !entry.name.endsWith('/'))
      const pmxEntries = files.filter((entry) => entry.name.toLowerCase().endsWith('.pmx'))
      if (pmxEntries.length === 0) throw new PlanInputError(`压缩包内没有 PMX：${resolved}`)
      const ranked = pmxEntries.map((entry) => ({
        label: entry.name,
        size: entry.size,
        entry,
        rank: rankPmxCandidate(entry.name, entry.size),
      })).sort(compareRanked)
      const selected = ranked[0]
      try {
        const buffer = readArchiveEntry(resolved, selected.entry, { maxBytes: 180 * 1024 * 1024, sevenZipPath })
        selected.stats = parsePmxBuffer(buffer)
        const slash = selected.label.lastIndexOf('/')
        const pmxDir = slash >= 0 ? selected.label.slice(0, slash) : ''
        const pathSet = new Set(files.map((f) => f.name.toLowerCase()))
        const baseSet = new Set(files.map((f) => basenameOfZipPath(f.name).toLowerCase()))
        selected.textureCheck = checkMissingTextures(selected.stats.textures, pmxDir, pathSet, baseSet)
      } catch (error) {
        selected.parseError = error instanceof Error ? error.message : String(error)
      }
      return {
        container: listing.format,
        backend: listing.backend,
        source: resolved,
        candidates: ranked,
        selected,
        warning: '',
      }
    }

    throw new PlanInputError(`不支持的模型源文件类型：${extension || '无扩展名'}。请提供 .pmx、模型目录或 .zip/.rar/.7z。`)
  }

  if (stat.isDirectory()) {
    const allFiles = walkFiles(resolved, { maxDepth: 8 })
    const pmxFiles = allFiles.filter((file) => file.toLowerCase().endsWith('.pmx'))
    if (pmxFiles.length === 0) throw new PlanInputError(`模型目录内没有 PMX：${resolved}`)
    const relAll = allFiles.map((abs) => path.relative(resolved, abs).replaceAll('\\', '/'))
    const pathSet = new Set(relAll.map((f) => f.toLowerCase()))
    const baseSet = new Set(relAll.map((f) => basenameOfZipPath(f).toLowerCase()))
    const candidates = pmxFiles.map((file) => {
      const childStat = fs.statSync(file)
      const rel = path.relative(resolved, file).replaceAll('\\', '/')
      return {
        label: rel,
        size: childStat.size,
        path: file,
        rank: rankPmxCandidate(rel, childStat.size),
      }
    }).sort(compareRanked)
    const selected = candidates[0]
    try {
      selected.stats = parsePmxFile(selected.path)
      const slash = selected.label.lastIndexOf('/')
      const pmxDir = slash >= 0 ? selected.label.slice(0, slash) : ''
      selected.textureCheck = checkMissingTextures(selected.stats.textures, pmxDir, pathSet, baseSet)
    } catch (error) {
      selected.parseError = error instanceof Error ? error.message : String(error)
    }
    return { container: 'directory', backend: 'fs', source: resolved, candidates, selected, warning: '' }
  }

  throw new PlanInputError(`不支持的模型源：${resolved}`)
}

export function inspectVoiceSource(sourcePath, { sevenZipPath } = {}) {
  const resolved = path.resolve(sourcePath)
  if (!fs.existsSync(resolved)) throw new PlanInputError(`语音路径不存在：${resolved}`)
  const stat = fs.statSync(resolved)
  let items = []
  let readHeader = null

  if (stat.isFile()) {
    const extension = path.extname(resolved).toLowerCase()
    if (ARCHIVE_PATTERN.test(extension)) {
      let listing
      try {
        listing = listArchiveEntries(resolved, { sevenZipPath })
      } catch (error) {
        throw new PlanInputError(`无法读取语音压缩包：${error instanceof Error ? error.message : String(error)}`)
      }
      const files = listing.entries.filter((entry) => !entry.isDirectory && !entry.name.endsWith('/'))
      items = files.map((entry) => ({ name: entry.name, entry, size: entry.size }))
      readHeader = (_target, item) => {
        if (!item?.entry || item.size > 32 * 1024 * 1024) return { valid: false, error: '跳过过大压缩包 WAV 头部读取' }
        const buf = readArchiveEntry(resolved, item.entry, { maxBytes: 32 * 1024 * 1024, sevenZipPath })
        return parseWavHeader(buf)
      }
    } else {
      items = [{ name: path.basename(resolved), path: resolved, size: stat.size }]
      readHeader = (filePath) => parseWavFile(filePath)
    }
  } else if (stat.isDirectory()) {
    const files = walkFiles(resolved, { maxDepth: 6 })
    items = files.map((abs) => ({ name: path.relative(resolved, abs).replaceAll('\\', '/'), path: abs, size: fs.statSync(abs).size }))
    readHeader = (filePath) => parseWavFile(filePath)
  } else {
    throw new PlanInputError(`不支持的语音源：${resolved}`)
  }

  const allAudioItems = items.filter((item) => AUDIO_PATTERN.test(item.name))
  const previewItems = allAudioItems.filter((item) => /(?:^|[\\/])(冲刺语音预览|preview)[\\/]/iu.test(item.name))
  const previewSet = new Set(previewItems)
  const audioItems = allAudioItems.filter((item) => !previewSet.has(item))
  const arcFiles = items.map((item) => item.name).filter((name) => name.toLowerCase().endsWith('.arc'))
  const docs = items.map((item) => item.name).filter((name) => /\.(csv|txt|md)$/iu.test(name))

  // Limit archive WAV header reads to first 64 WAVs for speed; filesystem reads are tiny (64 KiB each).
  const wavInspectionPool = stat.isDirectory() ? audioItems : audioItems.slice(0, 64)
  const catalog = inspectAudioCatalog(wavInspectionPool, { readHeader })

  return {
    source: resolved,
    audioFiles: audioItems.map((item) => item.name),
    audioCount: audioItems.length,
    previewCount: previewItems.length,
    arcFiles,
    arcCount: arcFiles.length,
    docs,
    catalog,
    warning: audioItems.length === 0
      ? (previewItems.length > 0
        ? `只发现 ${previewItems.length} 个冲刺语音预览，没有发现完整源语音库；预览 WAV 不能当作源素材。`
        : '没有发现 WAV/MP3/FLAC/OGG 音频源；不能直接作为新语音源。')
      : '',
  }
}

export function detectMode(sourcePath, kind = 'auto', { sevenZipPath } = {}) {
  if (kind === 'model' || kind === 'voice') return kind
  const resolved = path.resolve(sourcePath)
  if (!fs.existsSync(resolved)) return 'model'
  const stat = fs.statSync(resolved)
  if (stat.isFile()) {
    const extension = path.extname(resolved).toLowerCase()
    if (AUDIO_PATTERN.test(extension)) return 'voice'
    if (extension === '.pmx') return 'model'
    if (ARCHIVE_PATTERN.test(extension)) {
      try {
        const entries = listArchiveEntries(resolved, { sevenZipPath }).entries.filter((e) => !e.isDirectory && !e.name.endsWith('/'))
        const hasPmxOrArc = entries.some((entry) => /\.(pmx|arc)$/iu.test(entry.name))
        const audioCount = entries.filter((entry) => AUDIO_PATTERN.test(entry.name)).length
        if (!hasPmxOrArc && audioCount > 0) return 'voice'
      } catch {
        // let model inspection surface archive error
      }
      return 'model'
    }
    if (extension === '.arc') return /uplvoice\d{2}_veng\.arc/iu.test(path.basename(resolved)) ? 'voice' : 'model'
    return 'model'
  }
  const files = walkFiles(resolved, { maxDepth: 4 })
  if (files.some((file) => file.toLowerCase().endsWith('.pmx'))) return 'model'
  if (files.some((file) => AUDIO_PATTERN.test(file))) return 'voice'
  if (/[\\/](?:语音|voices?)[\\/]/iu.test(`${resolved}${path.sep}`) || files.some((file) => /uPlVoice\d{2}_veng\.arc$/iu.test(file))) return 'voice'
  return 'model'
}

export function targetFromInput(rawTarget, profile) {
  const raw = String(rawTarget ?? '').trim()
  const available = profile.characterOrder.map((id) => `${profile.characters[id].zh}/${profile.characters[id].en}(${profile.characters[id].slot})`).join('、')
  if (!raw) throw new PlanInputError(`缺少 target。${profile.zhName}（${profile.id}）可用目标：${available}。`)
  const target = profile.detectTarget(raw)
  if (!target) {
    // Allow plain 0..7 slot digit for RE6
    if (profile.id === 're6') {
      const normalized = raw.toLowerCase().replace(/^upl0?(\d)$/u, '0$1')
      const hit = profile.characterOrder.find((id) => {
        const idx = profile.characters[id]?.voice?.index
        return `0${idx}` === normalized || String(idx) === raw
      })
      if (hit) return hit
    }
    throw new PlanInputError(`在 ${profile.zhName}（${profile.id}）中无法识别目标角色“${raw}”。可用：${available}。`)
  }
  return target
}

function resolvePipeline(profile, rawPipeline) {
  const key = (rawPipeline && String(rawPipeline).trim()) || profile.defaultPipeline
  const pipeline = profile.pipelines?.[key]
  if (!pipeline) {
    const available = Object.keys(profile.pipelines || {}).join('、')
    throw new PlanInputError(`游戏 ${profile.id} 不存在路线“${key}”。可用路线：${available}`)
  }
  return pipeline
}

/**
 * Side-effect-free inspection of a source model or voice library against a game profile.
 */
export function inspectSource({
  source,
  game = 're6',
  target: rawTarget = null,
  kind = 'auto',
  pipeline: rawPipeline = null,
  config = {},
}) {
  if (typeof source !== 'string' || source.trim() === '') {
    throw new PlanInputError('缺少 source。请提供模型 PMX/目录/压缩包或语音源路径。')
  }
  const sourcePath = path.resolve(source.trim())
  if (!fs.existsSync(sourcePath)) throw new PlanInputError(`源路径不存在：${sourcePath}`)
  const profile = getProfile(game, config.dataDir)
  const pipeline = resolvePipeline(profile, rawPipeline)
  const target = rawTarget ? targetFromInput(rawTarget, profile) : null
  const mode = detectMode(sourcePath, kind, { sevenZipPath: config.sevenZipPath })

  if (mode === 'voice') {
    if (!profile.supportedModes.includes('voice')) {
      throw new PlanInputError(`游戏 ${profile.zhName}（${profile.id}）当前配置未启用语音替换模式。`)
    }
    const voiceInfo = inspectVoiceSource(sourcePath, { sevenZipPath: config.sevenZipPath })
    const cat = voiceInfo.catalog
    const lines = [
      `源语音体检 | ${profile.zhName}（${profile.id}）| ${path.basename(sourcePath)}`,
      `可用音频：${voiceInfo.audioCount} 个${voiceInfo.previewCount ? `（另有 ${voiceInfo.previewCount} 个预览）` : ''}；成品 ARC：${voiceInfo.arcCount} 个；文档：${voiceInfo.docs.length} 个`,
      `格式分布：${Object.entries(cat.byExtension).map(([k, v]) => `.${k}×${v}`).join('、') || '无'}`,
    ]
    if (cat.wavInspected > 0) {
      lines.push(`WAV 体检（抽检 ${cat.wavInspected} 个，异常 ${cat.invalidWavs} 个）：采样率 ${Object.entries(cat.sampleRates).map(([k, v]) => `${k}Hz×${v}`).join('、') || '—'}；声道 ${Object.entries(cat.channels).map(([k, v]) => `${k}ch×${v}`).join('、') || '—'}；时长 ${cat.minDurationSec.toFixed(2)}s–${cat.maxDurationSec.toFixed(2)}s（合计 ${cat.totalDurationSec.toFixed(1)}s）`)
    }
    const catSummary = Object.entries(cat.categories).filter(([, count]) => count > 0).map(([k, v]) => `${k}:${v}`).join('、')
    if (catSummary) lines.push(`文件名初分类：${catSummary}`)
    if (voiceInfo.warning) lines.push(`注意：${voiceInfo.warning}`)
    return {
      ok: true,
      mode: 'voice',
      game: profile.id,
      target,
      pipeline: pipeline.id,
      sourcePath,
      voiceInfo,
      summary: lines.join('\n'),
    }
  }

  const modelInfo = inspectModelSource(sourcePath, { sevenZipPath: config.sevenZipPath })
  const stats = modelInfo.selected?.stats ?? null
  let skeletonMapping = null
  let mappingPreset = null
  if (stats?.bones && pipeline.targetSkeleton) {
    skeletonMapping = mapSkeleton(stats.bones, pipeline.targetSkeleton)
    mappingPreset = generateMappingPresetJson(skeletonMapping)
  }

  const overLimitMaterials = (stats?.materials || []).filter((m) => m.overLimitRisk)
  const translucentMaterials = (stats?.materials || []).filter((m) => m.isTranslucent)
  const missingTextures = modelInfo.selected?.textureCheck?.missing || []

  const lines = [
    `源模型体检 | ${profile.zhName}（${profile.id} / ${pipeline.id}）| ${modelInfo.selected?.label || path.basename(sourcePath)}`,
  ]
  if (stats) {
    lines.push(`几何：${fmt(stats.vertexCount)} 顶点 / ${fmt(stats.triangleCount)} 三角 / ${fmt(stats.materialCount)} 材质 / ${fmt(stats.boneCount)} 骨（加权 ${fmt(stats.weights.weightedBoneCount)}）/ ${fmt(stats.textureCount)} 贴图 / ${fmt(stats.morphCount)} Morph`)
    lines.push(`姿态与尺寸：${stats.pose.detected}（${stats.pose.note}）；包围盒高 ${stats.bounds.height.toFixed(2)}`)
    lines.push(`权重体检：未加权顶点 ${stats.weights.unweightedVertices}，超 4 骨顶点 ${stats.weights.over4BonesVertices}，最大每顶点骨数 ${stats.weights.maxBonesPerVertex}`)
    if (skeletonMapping) {
      const s = skeletonMapping.stats
      const c = s.coverage
      lines.push(`骨骼预映射（${pipeline.targetSkeleton.name}）：核心直映 ${s.mapped}，手指折叠 ${s.foldedFingers}，次级/物理 ${s.secondaryBones}，辅助 ${s.helperBones}，未知加权骨 ${s.unknownWeightedBones.length}；必需骨缺失 ${c.requiredTargetsMissing.length} 项；加权骨综合可解率 ${pct(c.weightedBoneResolvableRatio)}`)
      if (c.requiredTargetsMissing.length > 0) {
        lines.push(`  缺失必需骨：${c.requiredTargetsMissing.join('、')}`)
      }
      if (s.unknownWeightedBones.length > 0) {
        lines.push(`  未知加权骨（前 8）：${s.unknownWeightedBones.slice(0, 8).map((u) => `${u.sourceName}(${u.vertexCount}v→${u.suggestedAncestorTarget || '无祖先'})`).join('、')}`)
      }
    }
    lines.push(`材质与贴图风险：超 65,535 双面顶点数 ${overLimitMaterials.length} 个；半透明 ${translucentMaterials.length} 个；叠加/描边 ${stats.overlayLikeMaterials.length} 个；缺失贴图 ${missingTextures.length} 张`)
  } else if (modelInfo.selected?.parseError) {
    lines.push(`PMX 解析失败：${modelInfo.selected.parseError}`)
  } else if (modelInfo.warning) {
    lines.push(`注意：${modelInfo.warning}`)
  }

  return {
    ok: true,
    mode: 'model',
    game: profile.id,
    target,
    pipeline: pipeline.id,
    sourcePath,
    modelInfo,
    skeletonMapping,
    mappingPreset,
    risks: {
      overLimitMaterials: overLimitMaterials.map((m) => ({ name: m.name, uniqueVertexCount: m.uniqueVertexCount, doubleSidedVertices: m.doubleSidedVertices })),
      translucentMaterials: translucentMaterials.map((m) => ({ name: m.name, alpha: m.alpha })),
      overlayLikeMaterials: stats?.overlayLikeMaterials || [],
      missingTextures,
      unweightedVertices: stats?.weights?.unweightedVertices ?? 0,
      unknownWeightedBoneCount: skeletonMapping?.unknownWeightedBones?.length ?? 0,
      missingRequiredCanonicals: skeletonMapping?.stats?.coverage?.requiredTargetsMissing || [],
    },
    summary: lines.join('\n'),
  }
}

function modelPlanMarkdown({
  profile,
  pipeline,
  target,
  targetInput,
  sourcePath,
  modelInfo,
  skeletonMapping,
  character,
  masterResolution,
  index,
  generatedAt,
  overviewPath,
  presetPath,
}) {
  const stats = modelInfo.selected?.stats ?? null
  const pack = character.pack
  const blockedReasons = []
  const needMaster = Boolean(profile.requiresMasterForModel)
  if (needMaster && !masterResolution.masterPath) {
    blockedReasons.push(`缺少 ${profile.zhName}/${character.zh} 同目标本地母版（可用 --master 指定或 register_master 登记）`)
  }
  if (needMaster && !pack) {
    blockedReasons.push(`目标 ${character.zh}（${character.slot}）尚无已核验包槽位清单，须先补齐槽位审计`)
  }
  if (!modelInfo.selected) {
    blockedReasons.push(modelInfo.warning || '未找到可解析的主 PMX')
  } else if (modelInfo.selected.parseError) {
    blockedReasons.push(`主 PMX 读取失败：${modelInfo.selected.parseError}`)
  }
  if (masterResolution.warning && masterResolution.source === 'explicit' && !masterResolution.exists) {
    blockedReasons.push(masterResolution.warning)
  }

  const status = blockedReasons.length > 0 ? `受阻（${blockedReasons.length} 项）：${blockedReasons.join('；')}` : '待确认合同'
  const sourceTitle = modelInfo.selected ? path.basename(modelInfo.selected.label).replace(/\.pmx$/iu, '') : path.basename(sourcePath)

  const overLimit = (stats?.materials || []).filter((m) => m.overLimitRisk)
  const translucent = (stats?.materials || []).filter((m) => m.isTranslucent)
  const missingTextures = modelInfo.selected?.textureCheck?.missing || []

  const lines = []
  lines.push(`# ${profile.zhName} MOD 替换方案：${sourceTitle} → ${character.zh}`)
  lines.push('')
  lines.push(`> 状态：**${status}** · 生成于 ${generatedAt} · 游戏：${profile.zhName}（${profile.engine}） · 路线：${pipeline.name} · 目标：${targetDisplay(target, profile)}`)
  lines.push('> 边界：本方案由工具自动生成，未修改任何模型、压缩包或游戏文件。')
  lines.push('')

  lines.push('## 1. 输入资产与深度体检')
  lines.push(`- 源路径：\`${sourcePath}\`（${containerLabel(modelInfo.container)}，backend=${modelInfo.backend}）`)
  if (modelInfo.selected) {
    lines.push(`- 选定主 PMX：\`${modelInfo.selected.label}\`（${fmt(modelInfo.selected.size)} 字节；排序规则：排除武器/配件 + 最大体积）`)
    if (modelInfo.candidates.length > 1) {
      const others = modelInfo.candidates.slice(1, 7).map((item) => `\`${path.basename(item.label)}\`（${fmt(item.size)}B）`).join('、')
      lines.push(`- 同源其他 PMX（默认不进第一版）：${others}${modelInfo.candidates.length > 7 ? ' 等' : ''}`)
    }
  } else {
    lines.push(`- ⚠ 主 PMX：**未获取**。${modelInfo.warning}`)
  }

  if (stats) {
    lines.push(`- 基础统计：${stats.modelName ? `「${stats.modelName}」 ` : ''}${fmt(stats.vertexCount)} 顶点 / ${fmt(stats.triangleCount)} 三角 / ${fmt(stats.materialCount)} 材质 / ${fmt(stats.boneCount)} 骨（真实加权 ${fmt(stats.weights.weightedBoneCount)} 骨）/ ${fmt(stats.textureCount)} 贴图 / ${fmt(stats.morphCount)} Morph`)
    lines.push(`- 姿态与包围盒：**${stats.pose.detected}**（${stats.pose.note}）；高度 ${stats.bounds.height.toFixed(2)}（W=${stats.bounds.size[0].toFixed(2)}, D=${stats.bounds.size[2].toFixed(2)}）`)
    const wt = stats.weights.weightTypeCounts
    lines.push(`- 顶点权重：未加权 **${stats.weights.unweightedVertices}**，超 4 骨 **${stats.weights.over4BonesVertices}**，最大每顶点骨数 ${stats.weights.maxBonesPerVertex}（BDEF1:${fmt(wt.BDEF1)}, BDEF2:${fmt(wt.BDEF2)}, BDEF4:${fmt(wt.BDEF4)}, SDEF:${fmt(wt.SDEF)}, QDEF:${fmt(wt.QDEF)}）`)
    if (stats.weights.unweightedVertices > 0) {
      lines.push(`  - ⚠ 检测到 ${stats.weights.unweightedVertices} 个未加权顶点，绑定前必须修复或清理。`)
    }
    if (overLimit.length > 0) {
      lines.push(`- ⚠ **超 ${fmt(pipeline.maxVerticesPerSubmesh)} 双面顶点数风险材质（${overLimit.length} 个，必须显式拆子网格）**：${overLimit.map((m) => `「${m.name}」(唯一 ${fmt(m.uniqueVertexCount)} → 双面 ${fmt(m.doubleSidedVertices)})`).join('、')}`)
    } else {
      lines.push(`- 子网格顶点上限检查：全部 ${stats.materialCount} 个材质双面后均 ≤ ${fmt(pipeline.maxVerticesPerSubmesh)} 顶点（安全）。`)
    }
    if (translucent.length > 0) {
      lines.push(`- 半透明材质（需白名单显式决定保留/去透明/丢弃）：${translucent.slice(0, 15).map((m) => `「${m.name}」(α=${m.alpha.toFixed(2)})`).join('、')}${translucent.length > 15 ? ' 等' : ''}`)
    }
    if (stats.overlayLikeMaterials.length > 0) {
      lines.push(`- 叠加/描边/高光类材质（默认不直接塞进不透明路线）：${stats.overlayLikeMaterials.slice(0, 15).map((name) => `「${name}」`).join('、')}${stats.overlayLikeMaterials.length > 15 ? ' 等' : ''}`)
    }
    if (modelInfo.selected.textureCheck) {
      const tc = modelInfo.selected.textureCheck
      if (tc.missing.length > 0) {
        lines.push(`- ⚠ **贴图引用缺失（${tc.missing.length}/${tc.total}）**：${tc.missing.slice(0, 10).map((t) => `\`${t}\``).join('、')}${tc.missing.length > 10 ? ' 等' : ''}`)
      } else {
        lines.push(`- 贴图完整性：全部 ${tc.total} 张引用贴图已在源目录/压缩包中找到。`)
      }
    }
  } else if (modelInfo.selected?.parseError) {
    lines.push(`- ⚠ PMX 自动解析失败：${modelInfo.selected.parseError}`)
  }

  lines.push(`- 目标槽位：**${character.slot}**（${character.zh} / ${character.en}）；包口径：${pack ? pack.summary : '暂无固定槽位口径（需先审计）。'}`)
  lines.push('')

  lines.push('## 2. X→Y 骨骼预映射体检（源骨 → 目标骨架）')
  if (skeletonMapping) {
    const s = skeletonMapping.stats
    const c = s.coverage
    lines.push(`- 目标骨架：**${pipeline.targetSkeleton.name}**（上限 ${pipeline.targetSkeleton.maxBones} 骨；手指骨：${pipeline.supportsFingers ? '支持直接映射' : '不支持，自动折叠到手掌'}；每顶点上限 ${pipeline.maxBonesPerVertex} 骨）`)
    lines.push(`- 映射汇总：总骨 ${s.totalBones}（真实加权 ${s.weightedBones}）→ 核心直映 **${s.mapped}** · 手指折叠 **${s.foldedFingers}** · 头发/衣裙/饰品等次级骨 **${s.secondaryBones}** · IK/辅助骨 **${s.helperBones}** · 未知加权骨 **${s.unknownWeightedBones.length}**`)
    lines.push(`- 覆盖率：加权骨直接命中 ${pct(c.weightedBoneMappedRatio)}，含父链折叠综合可解 **${pct(c.weightedBoneResolvableRatio)}**；顶点-骨权重对直接命中 ${pct(c.weightedVertexMappedRatio)}，综合可解 **${pct(c.weightedVertexResolvableRatio)}**`)
    if (c.requiredTargetsMissing.length === 0) {
      lines.push(`- 核心必需骨架检查：全部 ${c.requiredTargetsPresent.length} 根必需核心骨已命中（0 缺失）。`)
    } else {
      lines.push(`- ⚠ **缺失必需核心骨（${c.requiredTargetsMissing.length} 根）**：${c.requiredTargetsMissing.join('、')}（需人工确认对应源骨名）。`)
    }
    if (s.unknownWeightedBones.length > 0) {
      lines.push('- **未知加权骨清单（按受影响顶点数排序，需在映射表中显式确认）**：')
      for (const u of s.unknownWeightedBones.slice(0, 20)) {
        lines.push(`  - \`${u.sourceName}\`（${fmt(u.vertexCount)} 顶点）→ 建议折叠祖先目标骨：\`${u.suggestedAncestorTarget || '无已映射祖先，须手工指定'}\`${u.suggestedAncestorSource ? `（经由源祖先 \`${u.suggestedAncestorSource}\`）` : ''}`)
      }
      if (s.unknownWeightedBones.length > 20) {
        lines.push(`  - …另有 ${s.unknownWeightedBones.length - 20} 根未知加权骨，详见 JSON 预设文件。`)
      }
    } else {
      lines.push('- 未知加权骨：**0 根**（全部加权骨均已识别或归入次级/物理骨链）。')
    }
    if (presetPath) {
      lines.push(`- 已导出 X→Y 骨名预映射 JSON 预设：\`${displayPath(presetPath)}\`（可直接供下游 Blender / Modding-Toolkit 脚本消费）`)
    }
  } else {
    lines.push('- 未运行骨骼预映射（源模型尚未成功解析或该路线未定义目标骨架）。')
  }
  lines.push('')

  lines.push('## 3. 母版与参考包解析')
  if (masterResolution.masterPath) {
    const srcLabel = { explicit: '用户显式指定 (--master)', registry: '本地注册表 (masters.json)', scanned: '本地扫描样例库自动优选' }[masterResolution.source] || masterResolution.source
    lines.push(`- 选定母版/基准包：**${masterResolution.record?.name || path.basename(masterResolution.masterPath)}**（来源：${srcLabel}）`)
    lines.push(`- 路径：\`${masterResolution.masterPath}\``)
    if (masterResolution.record?.sha256) lines.push(`- SHA-256：\`${masterResolution.record.sha256}\``)
    if (masterResolution.warning) lines.push(`- ⚠ 提示：${masterResolution.warning}`)
  } else if (needMaster) {
    lines.push(`- ⚠ **当前未找到同目标本地母版。** ${profile.masterRequirementNote || ''}`)
    lines.push('- 解决方式：使用 `register_master` 登记你本地已验收的同目标包，或直接在 `plan` 时通过 `--master "<路径>"` 指定。')
  } else {
    lines.push(`- ${profile.masterRequirementNote || '本游戏路线不强制依赖社区母版，可直接以游戏原生提取网格为基准。'}`)
  }
  if (character.sharedMenu) lines.push(`- 共享槽位/菜单提醒：${character.sharedMenu}`)
  lines.push('- 共同原则：只复用母版/基准包的通用架构、骨架、材质模板与打包校验流程，**绝不继承母版的角色专属外观修正**。')
  lines.push('')

  lines.push('## 4. 任务合同草案（用户确认前不写转换代码 / 不建工程 / 不动游戏）')
  lines.push(`- 源模型：\`${modelInfo.selected?.label ?? '待确认主 PMX'}\`（仅主本体；武器/附件/其他形态默认不进第一版）`)
  lines.push(`- 游戏与路线：${profile.zhName}（${profile.id}） / ${pipeline.name}（\`${pipeline.id}\`）`)
  lines.push(`- 目标角色与槽位：${character.zh}（${character.en}，${character.slot}）`)
  lines.push(`- 母版/基准：${masterResolution.masterPath ? `\`${masterResolution.masterPath}\`` : (needMaster ? '缺失（须用户先指定）' : '游戏原版基准网格（RE-Asset-Library / 原生提取）')}`)
  lines.push('- 第一版必做：')
  pipeline.requiredWork.forEach((item, idx) => lines.push(`  ${idx + 1}. ${item}`))
  lines.push('- 第一版明确不做：')
  for (const item of pipeline.forbiddenV1) lines.push(`  - ${item}`)
  lines.push('- 验收方式：先通过离线校验（含 `verify` 工具复核最终压缩包），再由用户亲自实机；最多 3 轮反馈；用户确认定版后冻结。')
  lines.push('')

  lines.push('## 5. 针对本模型的定制关注点')
  const focusPoints = []
  if (stats?.pose?.detected === 'A-pose') {
    focusPoints.push(`**姿态烘焙**：本模型为 A-pose（双臂平均下垂约 ${Math.abs(((stats.pose.leftArmAngleDeg ?? 0) + (stats.pose.rightArmAngleDeg ?? 0)) / 2).toFixed(1)}°），导入后必须先抬平至目标基准姿态并应用烘焙，再执行权重映射/迁移。`)
  } else if (stats?.pose?.detected === 'T-pose') {
    focusPoints.push('**姿态检查**：本模型已接近 T-pose，重点核对肩宽、肩高比例与四肢关节对齐。')
  } else {
    focusPoints.push('**姿态核对**：未能自动判定 T-pose/A-pose，导入 Blender 后需人工检查双臂默认姿态并对齐目标骨架。')
  }
  if (overLimit.length > 0) {
    focusPoints.push(`**强制拆子网格**：材质 ${overLimit.map((m) => `「${m.name}」`).join('、')} 双面后超过 ${fmt(pipeline.maxVerticesPerSubmesh)} 顶点上限，导出前必须显式拆分。`)
  }
  if (translucent.length > 0 || (stats?.overlayLikeMaterials?.length || 0) > 0) {
    focusPoints.push(`**材质白名单核定**：存在 ${translucent.length} 个半透明材质和 ${stats?.overlayLikeMaterials?.length || 0} 个叠加/描边类材质，合同中需逐项写明保留、转不透明或丢弃理由。`)
  }
  if (missingTextures.length > 0) {
    focusPoints.push(`**补齐贴图**：有 ${missingTextures.length} 张 PMX 引用贴图在当前目录/压缩包中缺失，开工前须补齐或确认丢弃对应材质。`)
  }
  if (skeletonMapping && skeletonMapping.unknownWeightedBones.length > 0) {
    focusPoints.push(`**确认未知加权骨**：有 ${skeletonMapping.unknownWeightedBones.length} 根未知加权骨（重点关注顶点数最多的前几根），确认按建议祖先骨折叠还是单独处理。`)
  }
  focusPoints.forEach((item, idx) => lines.push(`${idx + 1}. ${item}`))
  lines.push('')

  lines.push('## 6. 离线验收门槛')
  for (const item of pipeline.offlineGates) lines.push(`- ${item}`)
  if (profile.id === 're6' && pack) {
    lines.push(`- RE6 目标包数量核对：${pack.arcCount} ARC = ${pack.bodyCount} 身体 + ${pack.supportCount} 隐藏支撑 + ${pack.texArcCount} 贴图包${pack.extras?.length ? ` + ${pack.extras.length} 个额外 ARC` : ''} + \`${pack.menu}\`；身体：${pack.bodies.join('、')}；贴图 ARC：${pack.texArcs}。`)
  }
  lines.push(`- 打包完成后，使用本工具 \`verify\` 动作对最终压缩包执行只读结构校验${profile.id === 're4r' ? '（并传入 Fluffy `installed.ini` 检测同角色底模互斥冲突）' : '（并传入 `--master` 做文件清单 diff）'}。`)
  lines.push('')

  lines.push('## 7. 已知限制与反馈熔断')
  for (const item of pipeline.limits) lines.push(`- ${item}`)
  for (const item of pipeline.feedbackRules) lines.push(`- ${item}`)
  lines.push('')

  lines.push(`## 8. 本地扫描到的同目标案例（${profile.zhName}）`)
  const cases = (index?.modelRecords || []).filter((record) => record.target === target && (!record.game || record.game === profile.id))
  if (cases.length === 0) {
    lines.push('- 当前扫描目录中暂无同目标模型案例。')
  } else {
    for (const record of cases.slice(0, 15)) {
      const countLabel = profile.id === 're6'
        ? `${record.arcCount} ARC / ${record.texCount} TEX`
        : `${record.components?.length || 0} 组件 / ${record.meshCount || 0} mesh / ${record.luaCount || 0} lua`
      lines.push(`- [${record.batch}] ${record.displayName || record.name}（${countLabel}；${record.status}）`)
    }
  }
  lines.push('')

  lines.push('## 9. 下一步')
  if (blockedReasons.length > 0) {
    lines.push('- 当前存在阻断项，不能直接开工：')
    for (const reason of blockedReasons) lines.push(`  - ${reason}`)
  } else {
    lines.push('- 将本方案作为任务合同发给用户确认（源 PMX、目标角色与路线、母版/基准、未知骨与材质处理策略、验收标准）；确认后再进入 Blender/引擎工具转换。')
  }
  lines.push(`- 完整经验总览：\`${displayPath(overviewPath)}\``)
  lines.push('')
  lines.push('---')
  lines.push(`由 mod_assistant 自动生成 · game=${profile.id} · pipeline=${pipeline.id} · targetInput="${targetInput}" -> ${target}`)

  return { markdown: lines.join('\n'), status, blockedReasons }
}

function voicePlanMarkdown({ profile, target, targetInput, sourcePath, voiceInfo, character, index, config, generatedAt, overviewPath }) {
  const voice = character.voice
  const gameDir = resolveGameDir(profile, config.gameDir, ['MOD_ASSISTANT_GAME_DIR', 'RE6_MOD_GAME_DIR', 'DSH_RE6_GAME_DIR'])
  const templatePath = gameDir ? path.resolve(gameDir, 'nativePC', 'arc', 'DX9', voice.arc) : null
  const templateExists = Boolean(templatePath && fs.existsSync(templatePath))
  const blockedReasons = []
  if (voiceInfo.audioCount === 0) blockedReasons.push(voiceInfo.warning || '未发现可用源音频')
  if (!templateExists) blockedReasons.push(`目标原版模板不存在：${templatePath || '(未配置 gameDir)'}`)
  const status = blockedReasons.length > 0 ? `受阻（${blockedReasons.length} 项）：${blockedReasons.join('；')}` : '待确认合同'

  const cat = voiceInfo.catalog
  const vr = profile.voiceRules
  const lines = []
  lines.push(`# ${profile.zhName} 语音替换方案：${parseSourceName(path.basename(sourcePath), target, profile)} → ${character.zh}`)
  lines.push('')
  lines.push(`> 状态：**${status}** · 生成于 ${generatedAt} · 目标：${targetDisplay(target, profile)} · 目标 ARC：\`${voice.arc}\``)
  lines.push('> 边界：本方案只读检查源音频与模板，未修改任何语音或游戏文件。')
  lines.push('')
  lines.push('## 1. 源音频深度体检与模板检查')
  lines.push(`- 语音源：\`${sourcePath}\`；可用音频 **${voiceInfo.audioCount}** 个${voiceInfo.previewCount ? `（另有 ${voiceInfo.previewCount} 个预览，不计入源库）` : ''}；格式分布：${Object.entries(cat.byExtension).map(([k, v]) => `.${k}×${v}`).join('、') || '无'}`)
  if (cat.wavInspected > 0) {
    lines.push(`- WAV 体检（${cat.wavInspected} 个，异常 ${cat.invalidWavs} 个）：采样率 ${Object.entries(cat.sampleRates).map(([k, v]) => `${k}Hz×${v}`).join('、') || '—'}；声道 ${Object.entries(cat.channels).map(([k, v]) => `${k}ch×${v}`).join('、') || '—'}；单条时长 ${cat.minDurationSec.toFixed(2)}s–${cat.maxDurationSec.toFixed(2)}s（合计 ${cat.totalDurationSec.toFixed(1)}s）`)
  }
  const catSummary = Object.entries(cat.categories).filter(([, count]) => count > 0).map(([k, v]) => `${k}:${v}`).join('、')
  if (catSummary) lines.push(`- 文件名事件初分类：${catSummary}`)
  lines.push(`- 目标原版模板：\`${templatePath || '未配置'}\`（**${templateExists ? '存在且只读' : '缺失'}**）`)
  lines.push(`- 目标槽数策略：${vr.slotCountPolicy.description}`)
  lines.push('')
  lines.push('## 2. 语音替换规则与参数（可配置默认）')
  lines.push(`- ${vr.pairingText}`)
  lines.push(`- 模板约束：${vr.templatePolicy.description}`)
  lines.push(`- 变调预补偿：${vr.pitchCompensation.description}`)
  lines.push(`- 响度与限幅：${vr.loudness.description}；${vr.limiter.description}`)
  lines.push(`- ADPCM 重建：${vr.rebuild.description}`)
  for (const item of vr.slotDefaults) lines.push(`- ${item}`)
  lines.push('')
  lines.push('## 3. 执行步骤')
  vr.method.forEach((step, idx) => lines.push(`${idx + 1}. ${step}`))
  lines.push('')
  lines.push('## 4. 离线验收门槛')
  for (const item of vr.verification) lines.push(`- ${item}`)
  lines.push('')
  lines.push('## 5. 本地扫描到的同目标语音案例')
  const cases = (index?.voiceRecords || []).filter((record) => record.target === target)
  if (cases.length === 0) lines.push('- 当前扫描目录中暂无同目标语音案例。')
  for (const record of cases) {
    lines.push(`- ${record.name}：\`${record.voiceArc || 'ARC 待核对'}\`；${record.bareArc ? '单 ARC 裸包' : `${record.csvCount} CSV / ${record.audioCount} 预览音频`}（${record.status}）`)
  }
  lines.push('')
  lines.push('## 6. 下一步')
  if (blockedReasons.length > 0) {
    for (const r of blockedReasons) lines.push(`- 阻断：${r}`)
  } else {
    lines.push('- 请用户确认合同（源音频、目标 ARC、槽位策略、是否启用 +6 半音、目标响度），确认后再开始转换。')
  }
  lines.push(`- 完整经验总览：\`${displayPath(overviewPath)}\``)
  lines.push('')
  lines.push('---')
  lines.push(`由 mod_assistant 自动生成 · game=${profile.id} · mode=voice · targetInput="${targetInput}" -> ${target}`)
  return { markdown: lines.join('\n'), status, blockedReasons, templatePath, templateExists }
}

function clipSummary(text) {
  if (text.length <= MAX_SUMMARY_CHARS) return text
  return `${text.slice(0, MAX_SUMMARY_CHARS - 80)}\n…输出已截断；请查看完整方案文件。`
}

export function writePlan(outputDir, filenameBase, markdown) {
  fs.mkdirSync(outputDir, { recursive: true })
  const stamp = formatDate()
  const safeBase = sanitizeFilePart(filenameBase)
  let planPath = path.join(outputDir, `${safeBase}_${stamp}.md`)
  if (fs.existsSync(planPath)) planPath = path.join(outputDir, `${safeBase}_${stamp}_${Math.random().toString(36).slice(2, 6)}.md`)
  fs.writeFileSync(planPath, markdown, 'utf8')
  return planPath
}

export function generatePlan({
  source,
  game = 're6',
  target: rawTarget,
  kind = 'auto',
  pipeline: rawPipeline = null,
  master: explicitMaster = null,
  writePreset = false,
  dryRun = false,
  config,
  index,
  now = new Date(),
}) {
  if (typeof source !== 'string' || source.trim() === '') {
    throw new PlanInputError('缺少 source。请提供模型 PMX/目录/压缩包（或语音源文件夹）路径。')
  }
  const sourcePath = path.resolve(source.trim())
  if (!fs.existsSync(sourcePath)) throw new PlanInputError(`源路径不存在：${sourcePath}`)

  const profile = getProfile(game, config.dataDir)
  const pipeline = resolvePipeline(profile, rawPipeline)
  const target = targetFromInput(rawTarget, profile)
  const character = profile.characters[target]
  const mode = detectMode(sourcePath, kind, { sevenZipPath: config.sevenZipPath })
  const generatedAt = now.toISOString().replace('T', ' ').replace(/\.\d+Z$/u, ' UTC')
  const sourceBase = parseSourceName(path.basename(sourcePath), target, profile) || path.basename(sourcePath)
  const overviewPath = path.join(config.reportDir, `${profile.id.toUpperCase()}_${REPORT_FILENAME}`)

  if (mode === 'voice') {
    if (!profile.supportedModes.includes('voice')) {
      throw new PlanInputError(`游戏 ${profile.zhName}（${profile.id}）当前不支持语音替换方案。`)
    }
    const voiceInfo = inspectVoiceSource(sourcePath, { sevenZipPath: config.sevenZipPath })
    const planResult = voicePlanMarkdown({
      profile, target, targetInput: rawTarget, sourcePath, voiceInfo, character, index, config, generatedAt, overviewPath,
    })
    const filenameBase = `${profile.id}_${sourceBase}替换${character.zh}语音_方案`
    const planPath = dryRun ? null : writePlan(config.outputDir, filenameBase, planResult.markdown)
    const warnings = [...planResult.blockedReasons]
    const summaryLines = [
      `${profile.zhName} 语音方案 | ${sourceBase} → ${character.zh} | 状态：${planResult.status}`,
      `源音频：${voiceInfo.audioCount} 个可用${voiceInfo.previewCount ? `（另有 ${voiceInfo.previewCount} 个预览）` : ''}；WAV 体检：${voiceInfo.catalog.wavInspected} 个`,
      `目标：${character.voice.arc}（模板：${planResult.templateExists ? planResult.templatePath : '缺失'}）`,
      planPath ? `完整方案：${planPath}` : '（dry-run：未写入方案文件）',
      ...(warnings.length ? [`阻断/告警：${warnings.join('；')}`] : []),
      '提醒：模板只读；确认合同前不写转换代码、不动游戏文件。',
    ]
    return {
      ok: true,
      game: profile.id,
      pipeline: pipeline.id,
      status: planResult.status,
      blockedReasons: planResult.blockedReasons,
      mode: 'voice',
      target,
      targetZh: character.zh,
      sourcePath,
      planPath,
      summary: clipSummary(summaryLines.join('\n')),
      planMarkdown: planResult.markdown,
      warnings,
    }
  }

  const modelInfo = inspectModelSource(sourcePath, { sevenZipPath: config.sevenZipPath })
  const stats = modelInfo.selected?.stats ?? null
  const skeletonMapping = stats?.bones && pipeline.targetSkeleton ? mapSkeleton(stats.bones, pipeline.targetSkeleton) : null
  const mappingPreset = skeletonMapping ? generateMappingPresetJson(skeletonMapping) : null
  const masterResolution = resolveMaster({
    dataDir: config.dataDir,
    game: profile.id,
    target,
    kind: 'model',
    explicitMasterPath: explicitMaster,
    index,
  })

  const filenameBase = `${profile.id}_${sourceBase}替换${character.zh}_方案`
  let presetPath = null
  if (writePreset && !dryRun && mappingPreset) {
    fs.mkdirSync(config.outputDir, { recursive: true })
    presetPath = path.join(config.outputDir, `${sanitizeFilePart(filenameBase)}_bone_map_${formatDate(now)}.json`)
    fs.writeFileSync(presetPath, `${JSON.stringify(mappingPreset, null, 2)}\n`, 'utf8')
  }

  const planResult = modelPlanMarkdown({
    profile,
    pipeline,
    target,
    targetInput: rawTarget,
    sourcePath,
    modelInfo,
    skeletonMapping,
    character,
    masterResolution,
    index,
    generatedAt,
    overviewPath,
    presetPath,
  })
  const planPath = dryRun ? null : writePlan(config.outputDir, filenameBase, planResult.markdown)

  const warnings = [
    ...planResult.blockedReasons,
    ...(masterResolution.warning && !planResult.blockedReasons.includes(masterResolution.warning) ? [masterResolution.warning] : []),
    ...((modelInfo.selected?.textureCheck?.missing?.length || 0) > 0 ? [`缺失 ${modelInfo.selected.textureCheck.missing.length} 张贴图`] : []),
    ...((stats?.weights?.unweightedVertices || 0) > 0 ? [`存在 ${stats.weights.unweightedVertices} 个未加权顶点`] : []),
    ...((skeletonMapping?.stats?.coverage?.requiredTargetsMissing?.length || 0) > 0 ? [`缺失核心必需骨：${skeletonMapping.stats.coverage.requiredTargetsMissing.join('、')}`] : []),
  ]

  const summaryLines = [
    `${profile.zhName} MOD 方案 | ${path.basename(modelInfo.selected?.label ?? sourceBase).replace(/\.pmx$/iu, '')} → ${character.zh}（${character.slot}）| 路线：${pipeline.id} | 状态：${planResult.status}`,
    `主 PMX：${modelInfo.selected ? `${modelInfo.selected.label}（${fmt(modelInfo.selected.size)}B）` : (modelInfo.warning || '未读取')}`,
  ]
  if (stats) {
    summaryLines.push(`PMX：${fmt(stats.vertexCount)} 顶点 / ${fmt(stats.triangleCount)} 三角 / ${fmt(stats.materialCount)} 材质 / ${fmt(stats.boneCount)} 骨（加权 ${stats.weights.weightedBoneCount}）· 姿态 ${stats.pose.detected}`)
  }
  if (skeletonMapping) {
    const s = skeletonMapping.stats
    summaryLines.push(`骨骼预映射：直映 ${s.mapped} · 手指折叠 ${s.foldedFingers} · 次级/物理 ${s.secondaryBones} · 未知加权 ${s.unknownWeightedBones.length} · 综合可解 ${pct(s.coverage.weightedBoneResolvableRatio)}`)
  }
  summaryLines.push(`母版/基准：${masterResolution.masterPath ? `${masterResolution.masterPath}（${masterResolution.source}）` : (profile.requiresMasterForModel ? '缺失（可用 --master 指定或 register_master 登记）' : '使用游戏原生基准网格')}`)
  if (planPath) summaryLines.push(`完整方案：${planPath}`)
  else summaryLines.push('（dry-run：未写入方案文件）')
  if (presetPath) summaryLines.push(`骨名映射 JSON：${presetPath}`)
  if (warnings.length) summaryLines.push(`阻断/告警：${warnings.join('；')}`)
  summaryLines.push('提醒：合同确认前不写转换代码、不建工程、不动游戏文件；只继承母版通用架构，不继承角色专属修正。')

  return {
    ok: true,
    game: profile.id,
    pipeline: pipeline.id,
    status: planResult.status,
    blockedReasons: planResult.blockedReasons,
    mode: 'model',
    target,
    targetZh: character.zh,
    sourcePath,
    planPath,
    presetPath,
    masterPath: masterResolution.masterPath,
    masterSource: masterResolution.source,
    skeletonSummary: skeletonMapping?.stats ?? null,
    summary: clipSummary(summaryLines.join('\n')),
    planMarkdown: planResult.markdown,
    warnings,
  }
}
