/**
 * Shared multi-game MOD planning, inspection, master registry, and offline
 * package verification tool kernel.
 *
 * Consumed directly by CLI (`cli.mjs`), MCP server (`mcp-server.mjs`), and
 * the DSH host wrapper (`dsh-host/index.js`) with zero duplicated logic.
 *
 * Read-only on models, archives, and game files; never modifies or launches games.
 */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { getProfile, listProfiles, resolveGameDir } from './profiles/index.js'
import { loadIndex } from './scanner.js'
import { inspectSource, generatePlan, targetFromInput, PlanInputError } from './planner.js'
import { generateKnowledgeReport } from './report.js'
import { verifyPackage } from './verifier.js'
import { listRegisteredMasters, registerMasterEntry } from './registry.js'
import { listArchiveEntries } from './archive.js'
import { re6Profile } from './profiles/re6.js'

export const TOOL_NAME = 'mod_assistant'
export const COMPAT_TOOL_NAME = 're6_mod'

export const TOOL_DESCRIPTION = '多游戏 MOD 体检、方案规划与离线预校验助手（内置 RE6 与 RE4R，并支持 <dataDir>/profiles/*.json 自定义游戏；只读体检与出方案，不改模型、不打包、不安装、不启动游戏）。支持动作：inspect（只读体检 PMX 骨骼/权重/姿态/材质/缺贴图与 X→Y 骨名预映射，或语音 WAV 体检）、plan（生成差异化替换方案 Markdown 及可选骨名映射 JSON）、verify（离线校验候选包结构/槽位/modinfo/母版 diff/RE4R Fluffy installed.ini 冲突）、register_master（登记本地已验收母版到 masters.json）、masters（列出已登记母版与可用游戏配置）、knowledge（生成游戏规格与本地样例报告）、scan（刷新本地案例库索引）。'

export const COMPAT_TOOL_DESCRIPTION = '生化危机6（兼支持 RE4R/多游戏）MOD 方案与体检助手（mod_assistant 的向后兼容入口，默认 game="re6"）。支持 inspect / plan / verify / register_master / masters / knowledge / scan。只出方案与离线只读校验，不改模型、不打包、不安装、不启动游戏。'

export const TOOL_INPUT_SCHEMA = {
  type: 'object',
  properties: {
    action: {
      type: 'string',
      enum: ['inspect', 'plan', 'verify', 'masters', 'register_master', 'knowledge', 'scan'],
      description: 'inspect: 只读深度体检源模型/语音与骨名预映射；plan: 生成替换方案；verify: 离线校验候选包；register_master: 登记本地母版；masters: 列出已登记母版与游戏 Profile；knowledge: 输出规格与经验报告；scan: 刷新本地案例索引。',
    },
    game: {
      type: 'string',
      description: '游戏配置 ID 或别名（默认 re6）。内置：re6（生化6）、re4r（生化4重制版），支持自动读取 <dataDir>/profiles/*.json。verify 时可用 auto 自动识别。',
    },
    source: {
      type: 'string',
      description: 'inspect / plan 必填。模型路径（.pmx、目录、.zip/.rar/.7z）或语音源文件夹/压缩包。',
    },
    target: {
      type: 'string',
      description: 'plan / register_master 必填；inspect / verify / knowledge / masters 可选。如 里昂/Leon/雪莉/Sherry/艾达/Ada/阿什莉/Ashley 或槽位 uPl00..07 / cha0..6。',
    },
    kind: {
      type: 'string',
      enum: ['auto', 'model', 'voice'],
      description: 'inspect / plan / register_master 可选，默认 auto。',
    },
    pipeline: {
      type: 'string',
      description: '可选制作路线 Preset（如 re6 的 ada51 / custom；re4r 的 fluffy_re_engine）。',
    },
    master: {
      type: 'string',
      description: 'plan / verify / register_master 可选（register_master 必填）：指定本地母版包/目录路径，覆盖注册表默认项。',
    },
    candidate: {
      type: 'string',
      description: 'verify 必填：待离线校验的成品/候选压缩包（.zip/.rar/.7z）或解包目录路径。',
    },
    installedIni: {
      type: 'string',
      description: 'RE4R verify 可选：Fluffy Mod Manager 的 installed.ini 路径，用于检测与当前已启用 MOD 的路径互斥冲突。',
    },
    notes: {
      type: 'string',
      description: 'register_master 可选：备注说明。',
    },
    writePreset: {
      type: 'boolean',
      description: 'plan 可选：true 时同时在方案目录导出 X→Y 骨名预映射 JSON 预设文件。',
    },
    dryRun: {
      type: 'boolean',
      description: 'plan 可选：true 时不写方案文件到磁盘，仅返回体检结果与摘要。',
    },
    refresh: {
      type: 'boolean',
      description: 'true 时忽略缓存，重新扫描案例目录。',
    },
  },
  required: ['action'],
  additionalProperties: false,
}

export const CHARACTERS = re6Profile.characters
export const CHARACTER_ORDER = re6Profile.characterOrder

const LIB_DIR = path.dirname(fileURLToPath(import.meta.url))
const PACKAGE_ROOT = path.resolve(LIB_DIR, '..')

function readToolConfigFile() {
  const file = path.join(PACKAGE_ROOT, 'config.json')
  try {
    const raw = JSON.parse(fs.readFileSync(file, 'utf8'))
    return raw !== null && typeof raw === 'object' ? raw : {}
  } catch {
    return {}
  }
}

function envFirst(...names) {
  for (const name of names) {
    const value = process.env[name]
    if (typeof value === 'string' && value.trim() !== '') return value.trim()
  }
  return undefined
}

function nonEmpty(value) {
  return typeof value === 'string' && value.trim() !== '' ? value.trim() : ''
}

/**
 * Priority: explicit rawConfig > env var > config.json (tool root) > defaults.
 */
export function resolveConfig(rawConfig = {}, profile = null) {
  const file = readToolConfigFile()
  const input = rawConfig !== null && typeof rawConfig === 'object' ? rawConfig : {}
  const dataRoot = nonEmpty(input.dataDir)
    || envFirst('MOD_ASSISTANT_DATA_DIR', 'RE6_MOD_DATA_DIR', 'DSH_RE6_DATA_DIR')
    || nonEmpty(file.dataDir)
    || path.join(os.homedir(), 'RE6ModAssistant')

  const activeProfile = profile || getProfile(nonEmpty(input.game) || 're6', dataRoot)
  const gameSpecificEnv = activeProfile.id === 're4r'
    ? ['RE4R_MOD_GAME_DIR', 'MOD_ASSISTANT_GAME_DIR']
    : ['MOD_ASSISTANT_GAME_DIR', 'RE6_MOD_GAME_DIR', 'DSH_RE6_GAME_DIR']
  const gameDirRaw = nonEmpty(input.gameDir)
    || nonEmpty(file.gameDir)
    || resolveGameDir(activeProfile, null, gameSpecificEnv)
    || 'C:\\Program Files (x86)\\Steam\\steamapps\\common\\Resident Evil 6'

  const defaultExamplesForGame = activeProfile.id === 're4r'
    && !nonEmpty(input.examplesDir)
    && !nonEmpty(file.examplesDir)
    && !fs.existsSync(path.join(dataRoot, 'examples_re4r'))
    && activeProfile.defaultFluffyModsDirs?.find((d) => fs.existsSync(d))

  const pick = (key, fallback) => path.resolve(nonEmpty(input[key]) || nonEmpty(file[key]) || fallback)
  const sevenZipPath = nonEmpty(input.sevenZipPath)
    || envFirst('MOD_ASSISTANT_7Z_PATH', 'RE6_MOD_7Z_PATH', 'SEVEN_ZIP_PATH')
    || nonEmpty(file.sevenZipPath)
    || null

  const fluffyInstalledIni = nonEmpty(input.installedIni)
    || envFirst('RE4R_FLUFFY_INSTALLED_INI')
    || nonEmpty(file.fluffyInstalledIni)
    || (fs.existsSync('D:\\Games\\生化危机mod\\Games\\RE4R\\installed.ini') ? 'D:\\Games\\生化危机mod\\Games\\RE4R\\installed.ini' : null)

  return {
    dataDir: path.resolve(dataRoot),
    examplesDir: pick('examplesDir', defaultExamplesForGame || path.join(dataRoot, 'examples')),
    acceptedDir: pick('acceptedDir', path.join(dataRoot, 'deliverables')),
    outputDir: pick('outputDir', path.join(dataRoot, 'plans')),
    reportDir: pick('reportDir', path.join(dataRoot, 'knowledge')),
    cacheDir: pick('cacheDir', path.join(dataRoot, 'cache')),
    gameDir: path.resolve(gameDirRaw),
    sevenZipPath,
    fluffyInstalledIni,
  }
}

function errorMessage(error) {
  if (error instanceof PlanInputError) return error.message
  return error instanceof Error ? error.message : String(error)
}

function optionalTarget(rawTarget, profile) {
  if (typeof rawTarget !== 'string' || rawTarget.trim() === '') return null
  return targetFromInput(rawTarget, profile)
}

export async function runModTool(rawArgs, { config: rawConfig = {}, signal, defaultGame = 're6' } = {}) {
  const args = rawArgs !== null && typeof rawArgs === 'object' ? rawArgs : {}
  const action = typeof args.action === 'string' ? args.action.trim() : ''
  const validActions = ['inspect', 'plan', 'verify', 'masters', 'register_master', 'knowledge', 'scan']
  if (!validActions.includes(action)) {
    return { ok: false, action: String(action || 'unknown'), message: `action 必须是 ${validActions.join('、')} 之一。` }
  }
  if (signal?.aborted) return { ok: false, action, message: '操作已取消。' }

  try {
    const requestedGame = typeof args.game === 'string' && args.game.trim() !== '' ? args.game.trim() : defaultGame
    const bootstrapConfig = resolveConfig(rawConfig)
    const profile = (action === 'verify' && requestedGame.toLowerCase() === 'auto')
      ? null
      : getProfile(requestedGame, bootstrapConfig.dataDir)
    const config = resolveConfig(rawConfig, profile || getProfile(defaultGame, bootstrapConfig.dataDir))

    if (action === 'masters') {
      const target = optionalTarget(args.target, profile)
      const masters = listRegisteredMasters(config.dataDir, {
        game: typeof args.game === 'string' && args.game.trim() !== '' ? profile.id : undefined,
        target: target || undefined,
      })
      const profiles = listProfiles(config.dataDir)
      const lines = [
        `可用游戏配置（${profiles.length} 个）：${profiles.map((p) => `${p.id}（${p.zhName}，路线：${Object.keys(p.pipelines || {}).join('/')}）`).join('；')}`,
        `已登记本地母版（${masters.length} 条，注册表：${path.join(config.dataDir, 'masters.json')}）：`,
        ...(masters.length === 0
          ? ['- 暂无已登记母版。使用 register_master --game <game> --target <角色> --master "<路径>" 进行登记。']
          : masters.map((m) => `- [${m.game}/${m.target}${m.isDefault ? '/默认' : ''}] ${m.name} -> ${m.path}${m.exists ? '' : '（⚠ 路径失效）'}`)),
      ]
      return {
        ok: true,
        action,
        game: profile.id,
        profiles: profiles.map((p) => ({ id: p.id, name: p.name, zhName: p.zhName, engine: p.engine, pipelines: Object.keys(p.pipelines || {}), characters: p.characterOrder })),
        masters,
        message: lines.join('\n'),
      }
    }

    if (action === 'register_master') {
      const masterPath = nonEmpty(args.master) || nonEmpty(args.source)
      if (!masterPath) return { ok: false, action, message: 'action=register_master 需要提供 master（或 source）母版路径。' }
      const target = targetFromInput(args.target, profile)
      let stats = null
      if (/\.(zip|rar|7z)$/iu.test(masterPath) && fs.existsSync(masterPath)) {
        try {
          const listed = listArchiveEntries(masterPath, { sevenZipPath: config.sevenZipPath })
          const files = listed.entries.filter((e) => !e.isDirectory && !e.name.endsWith('/'))
          stats = {
            fileCount: files.length,
            arcCount: new Set(files.filter((f) => f.name.toLowerCase().endsWith('.arc')).map((f) => f.name.split('/').pop().toLowerCase())).size,
            texCount: new Set(files.filter((f) => /\.tex(?:\.\d+)?$/iu.test(f.name)).map((f) => f.name.split('/').pop().toLowerCase())).size,
            meshCount: files.filter((f) => /\.mesh(?:\.\d+)?$/iu.test(f.name)).length,
          }
        } catch {
          // non-fatal metadata scan
        }
      }
      const { record, registryPath } = registerMasterEntry(config.dataDir, {
        game: profile.id,
        target,
        kind: args.kind === 'voice' ? 'voice' : 'model',
        pipeline: nonEmpty(args.pipeline) || profile.defaultPipeline,
        path: masterPath,
        verified: true,
        notes: nonEmpty(args.notes),
        stats,
      })
      const message = [
        `已登记默认母版 | ${profile.zhName}（${profile.id}）→ ${profile.characters[target].zh}（${profile.characters[target].slot}）`,
        `名称：${record.name}`,
        `路径：${record.path}`,
        record.sha256 ? `SHA-256：${record.sha256}` : '类型：目录',
        `注册表：${registryPath}`,
      ].join('\n')
      return { ok: true, action, game: profile.id, target, record, registryPath, message }
    }

    if (action === 'inspect') {
      const result = inspectSource({
        source: args.source,
        game: profile.id,
        target: args.target,
        kind: ['auto', 'model', 'voice'].includes(args.kind) ? args.kind : 'auto',
        pipeline: args.pipeline,
        config,
      })
      const compact = {
        ok: result.ok,
        action,
        mode: result.mode,
        game: result.game,
        target: result.target,
        pipeline: result.pipeline,
        sourcePath: result.sourcePath,
        message: result.summary,
      }
      if (result.mode === 'voice') {
        compact.voiceInfo = result.voiceInfo
      } else {
        const sel = result.modelInfo?.selected
        const st = sel?.stats
        compact.model = {
          container: result.modelInfo.container,
          backend: result.modelInfo.backend,
          selectedLabel: sel?.label ?? null,
          selectedSize: sel?.size ?? null,
          candidateCount: result.modelInfo.candidates?.length ?? 0,
          otherCandidates: (result.modelInfo.candidates || []).slice(1, 10).map((c) => ({ label: c.label, size: c.size })),
          parseError: sel?.parseError ?? null,
          warning: result.modelInfo.warning || '',
          stats: st ? {
            version: st.version,
            encoding: st.encoding,
            modelName: st.modelName,
            vertexCount: st.vertexCount,
            triangleCount: st.triangleCount,
            materialCount: st.materialCount,
            boneCount: st.boneCount,
            textureCount: st.textureCount,
            morphCount: st.morphCount,
            bounds: st.bounds,
            pose: st.pose,
            weights: st.weights,
            materials: st.materials,
            textures: st.textures,
            overlayLikeMaterials: st.overlayLikeMaterials,
          } : null,
          textureCheck: sel?.textureCheck ?? null,
        }
        compact.skeletonSummary = result.skeletonMapping?.stats ?? null
        compact.mappingPreset = result.mappingPreset ?? null
        compact.risks = result.risks
      }
      return compact
    }

    if (action === 'verify') {
      const candidatePath = nonEmpty(args.candidate) || nonEmpty(args.source)
      if (!candidatePath) return { ok: false, action, message: 'action=verify 需要提供 candidate（或 source）待校验包路径。' }
      const installedIniPath = nonEmpty(args.installedIni) || ((requestedGame === 're4r' || requestedGame === 'auto') ? config.fluffyInstalledIni : null)
      const result = verifyPackage({
        candidatePath,
        game: requestedGame,
        target: args.target,
        masterPath: nonEmpty(args.master) || null,
        installedIniPath,
        dataDir: config.dataDir,
        sevenZipPath: config.sevenZipPath,
      })
      return {
        ...result,
        action,
        message: result.summary,
      }
    }

    if (action === 'scan') {
      const { index, cache } = await loadIndex({ ...config, game: profile.id, profile, refresh: true })
      const counts = index.summary
      const lines = [
        `${profile.zhName}（${profile.id}）案例索引已刷新（${cache === 'refreshed' ? '重新扫描' : '缓存'}）`,
        `案例目录：${config.examplesDir}`,
        `模型包 ${counts.modelZipCount} 条（已验收 ${counts.modelAcceptedCount} 条）；语音 ${counts.voiceModCount} 个；跳过 ${counts.skippedCount} 个；验收证据 ${counts.acceptedEvidenceCount} 条`,
        `按角色模型：${profile.characterOrder.map((id) => `${profile.characters[id].zh}${counts.targetModelCounts[id] ?? 0}`).join('、')}`,
        ...(profile.supportedModes.includes('voice')
          ? [`按角色语音：${profile.characterOrder.map((id) => `${profile.characters[id].zh}${counts.targetVoiceCounts[id] ?? 0}`).join('、')}`]
          : []),
        ...(index.warnings.slice(0, 4).map((item) => `注意：${item}`)),
        ...(index.warnings.length > 4 ? [`另有 ${index.warnings.length - 4} 条扫描提示。`] : []),
      ]
      return { ok: true, action, game: profile.id, message: lines.join('\n'), summary: counts, warnings: index.warnings }
    }

    const { index, cache } = await loadIndex({ ...config, game: profile.id, profile, refresh: args.refresh === true })
    if (action === 'knowledge') {
      const target = optionalTarget(args.target, profile)
      const result = generateKnowledgeReport(index, config, { game: profile.id, profile, target })
      return {
        ok: true,
        action,
        game: profile.id,
        message: result.summary,
        reportPath: result.reportPath,
        target,
        cache,
        warnings: index.warnings.slice(0, 6),
      }
    }

    // action === 'plan'
    if (typeof args.source !== 'string' || args.source.trim() === '') {
      return { ok: false, action, message: 'action=plan 需要 source：模型 PMX/目录/压缩包（或语音源文件夹）。' }
    }
    if (typeof args.target !== 'string' || args.target.trim() === '') {
      return { ok: false, action, message: `action=plan 需要 target（${profile.zhName} 可用：${profile.characterOrder.map((id) => profile.characters[id].zh).join('、')}）。` }
    }
    const kind = ['auto', 'model', 'voice'].includes(args.kind) ? args.kind : 'auto'
    const result = generatePlan({
      source: args.source,
      game: profile.id,
      target: args.target,
      kind,
      pipeline: args.pipeline,
      master: args.master,
      writePreset: args.writePreset === true,
      dryRun: args.dryRun === true,
      config,
      index,
    })
    return {
      ok: true,
      action,
      game: result.game,
      pipeline: result.pipeline,
      message: result.summary,
      planPath: result.planPath,
      presetPath: result.presetPath ?? null,
      masterPath: result.masterPath ?? null,
      masterSource: result.masterSource ?? null,
      mode: result.mode,
      target: result.target,
      targetZh: result.targetZh,
      status: result.status,
      blockedReasons: result.blockedReasons,
      sourcePath: result.sourcePath,
      skeletonSummary: result.skeletonSummary ?? null,
      cache,
      warnings: result.warnings,
    }
  } catch (error) {
    return {
      ok: false,
      action,
      message: `${TOOL_NAME} 失败：${errorMessage(error)}`,
      error: { name: error?.name ?? 'Error', message: errorMessage(error) },
    }
  }
}

export async function runRe6Tool(rawArgs, options = {}) {
  return runModTool(rawArgs, { ...options, defaultGame: 're6' })
}

export default runModTool
