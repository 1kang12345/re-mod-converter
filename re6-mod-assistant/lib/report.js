/**
 * Multi-game clean knowledge overview & per-character focused report generator.
 *
 * Strictly uses objective GameProfile data + user-registered local masters +
 * live scanned local records (zero hardcoded personal paths or author作品 names).
 */
import fs from 'node:fs'
import path from 'node:path'
import { getProfile } from './profiles/index.js'
import { listRegisteredMasters } from './registry.js'
import { REPORT_FILENAME } from './planner.js'

function masterLabelFor(target, registeredMasters, scannedModels, profile) {
  const reg = registeredMasters.find((m) => m.target === target && m.exists && m.isDefault)
    || registeredMasters.find((m) => m.target === target && m.exists)
  if (reg) return `${reg.name}（已登记）`
  const scanned = scannedModels.find((m) => m.target === target && m.accepted && m.complete)
    || scannedModels.find((m) => m.target === target && m.complete)
  if (scanned) return `${scanned.displayName || scanned.name}（本地扫描）`
  return profile.requiresMasterForModel ? '未登记（可用 register_master 或 --master）' : '使用游戏原生基准'
}

function summaryTable(profile, index, registeredMasters) {
  const lines = [
    '| 角色 | 槽位 | 包口径 | 本地模型样例 | 本地语音样例 | 当前母版/基准 |',
    '|---|---|---|---:|---:|---|',
  ]
  for (const id of profile.characterOrder) {
    const c = profile.characters[id]
    const models = (index.modelRecords || []).filter((r) => r.target === id)
    const voices = (index.voiceRecords || []).filter((r) => r.target === id)
    const packCol = c.pack
      ? (profile.id === 're6' ? `${c.pack.arcCount} ARC + ${c.pack.texCount} TEX` : `${c.pack.format} (${c.slot})`)
      : '未核验'
    const masterCol = masterLabelFor(id, registeredMasters, models, profile)
    lines.push(`| ${c.zh}（${c.en}） | \`${c.slot}\` | ${packCol} | ${models.length} | ${voices.length} | ${masterCol} |`)
  }
  return lines
}

function modelExamplesList(profile, index, target) {
  const records = (index.modelRecords || []).filter((r) => r.target === target)
  if (records.length === 0) return ['- 当前案例目录中暂无该角色的本地模型包。']
  return records.map((r) => {
    const detail = profile.id === 're6'
      ? `${r.arcCount} ARC + ${r.texCount} TEX`
      : `${r.components?.length || 0} 组件（mesh:${r.meshCount || 0}, tex:${r.texCount || 0}, lua:${r.luaCount || 0}）`
    const ver = r.version ? `；${r.version}` : ''
    return `- **[${r.batch}] ${r.displayName || r.name}** — ${detail}${ver}；${r.status}${r.evidence ? `（${r.evidence}）` : ''}`
  })
}

function voiceExamplesList(index, target) {
  const records = (index.voiceRecords || []).filter((r) => r.target === target)
  if (records.length === 0) return ['- 暂无本地语音样例。']
  return records.map((r) => `- **${r.name}** — \`${r.voiceArc || 'ARC 待核对'}\`；${r.bareArc ? '单 ARC 裸包' : `${r.csvCount} CSV + ${r.audioCount} 预览音频`}；${r.status}`)
}

export function buildOverview(index, config, { profile, registeredMasters }) {
  const defaultPipe = profile.pipelines[profile.defaultPipeline]
  const lines = []
  lines.push(`# ${profile.zhName}（${profile.name}）MOD 规格与本地经验总览`)
  lines.push('')
  lines.push(`> 游戏 ID：\`${profile.id}\` · 引擎：${profile.engine} · 案例目录：\`${index.examplesDir}\` · 扫描时间：${index.scannedAt}`)
  if (index.warnings?.length) {
    lines.push(`> 扫描提示：${index.warnings.slice(0, 6).join('；')}`)
  }
  lines.push('')
  lines.push(`**本地仓库统计：** 模型包 ${index.summary.modelZipCount} 条（已验收 ${index.summary.modelAcceptedCount} 条）；语音包 ${index.summary.voiceModCount} 个；已登记母版 ${registeredMasters.filter((m) => m.exists).length} 个；验收证据 ${index.summary.acceptedEvidenceCount} 条。`)
  lines.push('')
  lines.push('## 一、角色槽位与本地供给总览')
  lines.push('')
  lines.push(...summaryTable(profile, index, registeredMasters))
  lines.push('')
  lines.push('## 二、可选制作路线（Pipelines）')
  lines.push('')
  for (const pipe of Object.values(profile.pipelines || {})) {
    const isDef = pipe.id === profile.defaultPipeline ? '（默认）' : ''
    lines.push(`### ${pipe.name} \`${pipe.id}\`${isDef}`)
    lines.push(`- 骨架上限：${pipe.targetSkeleton?.maxBones ?? '不限'} 骨 · 手指骨支持：${pipe.supportsFingers ? '是' : '否'} · 每顶点骨上限：${pipe.maxBonesPerVertex} · 子网格顶点上限：${pipe.maxVerticesPerSubmesh}`)
    lines.push('- 第一版必做：')
    for (const item of pipe.requiredWork || []) lines.push(`  - ${item}`)
    lines.push('- 第一版不做：')
    for (const item of pipe.forbiddenV1 || []) lines.push(`  - ${item}`)
    lines.push('- 离线验收门槛：')
    for (const item of pipe.offlineGates || []) lines.push(`  - ${item}`)
    lines.push('')
  }
  if (defaultPipe?.feedbackPlaybook?.length) {
    lines.push('## 三、常见实机问题排查手册')
    lines.push('')
    lines.push('| 问题现象 | 建议处理方式 |')
    lines.push('|---|---|')
    for (const [issue, fix] of defaultPipe.feedbackPlaybook) {
      lines.push(`| ${issue} | ${fix} |`)
    }
    lines.push('')
  }
  lines.push('## 四、分角色槽位详情与本地样例')
  lines.push('')
  for (const id of profile.characterOrder) {
    const c = profile.characters[id]
    lines.push(`### ${c.zh} ${c.en}（\`${c.slot}\`）`)
    if (c.pack) lines.push(`- 包口径：${c.pack.summary}`)
    else lines.push('- 包口径：尚无已核验固定槽位清单，须先审计。')
    if (c.sharedMenu) lines.push(`- 共享菜单：${c.sharedMenu}`)
    if (c.voice) lines.push(`- 语音槽位：\`${c.voice.arc}\`（index ${String(c.voice.index).padStart(2, '0')}）`)
    const regs = registeredMasters.filter((m) => m.target === id)
    if (regs.length > 0) {
      lines.push(`- 已登记母版：${regs.map((m) => `\`${m.path}\`${m.isDefault ? ' [默认]' : ''}${m.exists ? '' : ' [失效]'}`).join('；')}`)
    }
    lines.push('- 角色要点：')
    for (const lesson of c.lessons || []) lines.push(`  - ${lesson}`)
    lines.push('- 本地模型样例：')
    lines.push(...modelExamplesList(profile, index, id).map((s) => `  ${s}`))
    if (profile.supportedModes.includes('voice')) {
      lines.push('- 本地语音样例：')
      lines.push(...voiceExamplesList(index, id).map((s) => `  ${s}`))
    }
    lines.push('')
  }
  if (profile.voiceRules) {
    lines.push('## 五、语音替换通用规范')
    lines.push('')
    lines.push(`- ${profile.voiceRules.pairingText}`)
    lines.push(`- ${profile.voiceRules.templatePolicy.description}`)
    lines.push(`- ${profile.voiceRules.slotCountPolicy.description}`)
    lines.push(`- ${profile.voiceRules.pitchCompensation.description}`)
    lines.push(`- ${profile.voiceRules.loudness.description}；${profile.voiceRules.limiter.description}`)
    lines.push(`- ${profile.voiceRules.rebuild.description}`)
    lines.push('')
  }
  lines.push('## 六、常用工作流命令')
  lines.push('')
  lines.push(`- 只读体检源模型与骨骼预映射：\`inspect --game ${profile.id} --source "<pmx/目录/zip/rar>"\``)
  lines.push(`- 生成替换方案：\`plan --game ${profile.id} --source "<源>" --target <角色> [--master "<母版>" --write-preset]\``)
  lines.push(`- 离线校验候选包：\`verify --game ${profile.id} --candidate "<包路径>" [--target <角色> --master "<母版>"]\``)
  lines.push(`- 登记本地母版：\`register_master --game ${profile.id} --target <角色> --master "<包路径>"\``)
  lines.push('')
  return lines.join('\n')
}

export function buildTargetReport(index, target, config, { profile, registeredMasters }) {
  const c = profile.characters[target]
  const regs = registeredMasters.filter((m) => m.target === target)
  const lines = []
  lines.push(`# ${profile.zhName} 角色规格聚焦：${c.zh}（${c.en}，\`${c.slot}\`）`)
  lines.push('')
  lines.push(`> 游戏：${profile.zhName}（${profile.id}） · 案例目录：\`${index.examplesDir}\``)
  lines.push('')
  lines.push('## 槽位与母版')
  lines.push(`- 包口径：${c.pack ? c.pack.summary : '暂无已核验槽位口径。'}`)
  if (c.sharedMenu) lines.push(`- 共享菜单：${c.sharedMenu}`)
  if (c.voice) lines.push(`- 语音槽位：\`${c.voice.arc}\``)
  if (regs.length > 0) {
    lines.push(`- 已登记母版：${regs.map((m) => `\`${m.path}\`${m.isDefault ? ' [默认]' : ''}${m.exists ? '' : ' [路径失效]'}`).join('；')}`)
  } else {
    lines.push(`- 已登记母版：无（${profile.masterRequirementNote || '可按需用 register_master 登记'}）`)
  }
  lines.push('')
  lines.push('## 角色经验要点')
  for (const item of c.lessons || []) lines.push(`- ${item}`)
  lines.push('')
  lines.push('## 本地模型样例')
  lines.push(...modelExamplesList(profile, index, target))
  if (profile.supportedModes.includes('voice')) {
    lines.push('')
    lines.push('## 本地语音样例')
    lines.push(...voiceExamplesList(index, target))
  }
  lines.push('')
  lines.push(`- 完整总览：\`${path.join(config.reportDir, `${profile.id.toUpperCase()}_${REPORT_FILENAME}`)}\``)
  lines.push('')
  return lines.join('\n')
}

export function generateKnowledgeReport(index, config, { game = 're6', profile: explicitProfile = null, target = null } = {}) {
  const profile = explicitProfile || getProfile(game, config.dataDir)
  const registeredMasters = listRegisteredMasters(config.dataDir, { game: profile.id })
  fs.mkdirSync(config.reportDir, { recursive: true })

  if (target) {
    const c = profile.characters[target]
    const reportPath = path.join(config.reportDir, `${profile.id.toUpperCase()}_${c.zh}_经验.md`)
    const markdown = buildTargetReport(index, target, config, { profile, registeredMasters })
    fs.writeFileSync(reportPath, markdown, 'utf8')
    const models = (index.modelRecords || []).filter((r) => r.target === target)
    const voices = (index.voiceRecords || []).filter((r) => r.target === target)
    const summary = [
      `${profile.zhName} 经验聚焦 | ${c.zh}（${c.en}，${c.slot}）`,
      `本地模型样例 ${models.length} 条；语音样例 ${voices.length} 个；已登记母版 ${registeredMasters.filter((m) => m.target === target && m.exists).length} 个`,
      `当前母版/基准：${masterLabelFor(target, registeredMasters, models, profile)}`,
      `完整聚焦报告：${reportPath}`,
    ].join('\n')
    return { ok: true, game: profile.id, reportPath, summary, markdown }
  }

  const reportPath = path.join(config.reportDir, `${profile.id.toUpperCase()}_${REPORT_FILENAME}`)
  const markdown = buildOverview(index, config, { profile, registeredMasters })
  fs.writeFileSync(reportPath, markdown, 'utf8')
  const grouped = profile.characterOrder.map((id) => {
    const c = profile.characters[id]
    const models = (index.modelRecords || []).filter((r) => r.target === id)
    const voices = (index.voiceRecords || []).filter((r) => r.target === id)
    const pack = c.pack ? (profile.id === 're6' ? `${c.pack.arcCount} ARC+${c.pack.texCount} TEX` : c.slot) : '无口径'
    return `${c.zh}(${c.slot})：模型${models.length}${profile.supportedModes.includes('voice') ? `/语音${voices.length}` : ''}，${pack}，基准：${masterLabelFor(id, registeredMasters, models, profile)}`
  })
  const summary = [
    `${profile.zhName}（${profile.id}）经验总览 | 模型包 ${index.summary.modelZipCount} 条 / 语音 ${index.summary.voiceModCount} 个 / 已登记母版 ${registeredMasters.filter((m) => m.exists).length} 个`,
    `可选路线：${Object.keys(profile.pipelines || {}).join('、')}（默认 ${profile.defaultPipeline}）`,
    `完整总览：${reportPath}`,
    ...grouped,
  ].join('\n')
  return { ok: true, game: profile.id, reportPath, summary, markdown }
}
