/**
 * Resident Evil 4 Remake (RE Engine + Fluffy Mod Manager) game profile.
 *
 * Zero-dependency, zero personal paths/authors. File extension versions and
 * character slot prefixes reflect the RE4R Fluffy / RE-Mesh-Editor workflow.
 */

const RE4R_CHARACTER_ORDER = ['leon', 'ashley', 'ada', 'luis', 'krauser', 'hunk', 'wesker']

const RE4R_SLOT_NUMBERS = {
  leon: 0,
  ashley: 1,
  luis: 2,
  ada: 3,
  krauser: 4,
  hunk: 5,
  wesker: 6,
}

function re4rFingerTargets() {
  const reNames = { thumb: 'thumb', index: 'index', middle: 'middle', ring: 'ring', pinky: 'little' }
  const targets = {}
  for (const [finger, reName] of Object.entries(reNames)) {
    for (let phalanx = 1; phalanx <= 3; phalanx += 1) {
      for (const side of ['l', 'r']) {
        targets[`${finger}_${phalanx}_${side}`] = `${side}_hand_${reName}_${phalanx - 1}`
      }
    }
  }
  return targets
}

const RE4R_HUMANOID_TARGET_BONES = {
  root: 'root',
  hips: 'hips',
  spine: 'spine_0',
  chest: 'spine_1',
  upper_chest: 'spine_2',
  neck: 'neck_0',
  head: 'head',
  shoulder_l: 'l_arm_clavicle',
  upper_arm_l: 'l_arm_humerus',
  lower_arm_l: 'l_arm_radius',
  hand_l: 'l_arm_wrist',
  shoulder_r: 'r_arm_clavicle',
  upper_arm_r: 'r_arm_humerus',
  lower_arm_r: 'r_arm_radius',
  hand_r: 'r_arm_wrist',
  upper_leg_l: 'l_leg_femur',
  lower_leg_l: 'l_leg_tibia',
  foot_l: 'l_leg_ankle',
  toe_l: 'l_leg_ball',
  upper_leg_r: 'r_leg_femur',
  lower_leg_r: 'r_leg_tibia',
  foot_r: 'r_leg_ankle',
  toe_r: 'r_leg_ball',
  ...re4rFingerTargets(),
}

const RE4R_REQUIRED_CANONICALS = [
  'hips', 'spine', 'chest', 'neck', 'head',
  'shoulder_l', 'upper_arm_l', 'lower_arm_l', 'hand_l',
  'shoulder_r', 'upper_arm_r', 'lower_arm_r', 'hand_r',
  'upper_leg_l', 'lower_leg_l', 'foot_l',
  'upper_leg_r', 'lower_leg_r', 'foot_r',
]

const RE4R_FEEDBACK_PLAYBOOK = [
  [
    '角色模型不显示/回退原版',
    '检查目标角色槽位路径（_chainsaw/character/ch/chaN/）、Fluffy 启用状态、installed.ini 段和 .mesh 版本后缀；确认没有同时启用其他同角色替换模组。',
  ],
  [
    '纹理缺失/紫黑/材质错误',
    '检查 .mdf2 内纹理路径、大小写和 .tex.<version> 文件名；确认所需松散 .tex 已随包提供，或 addon 覆盖顺序正确。',
  ],
  [
    '头发/裙子/披风穿模或抖动异常',
    '检查 .chain 物理链、碰撞体与相应顶点权重；仅在用户授权后按点名部件调整，保留未涉及部件差异为 0 的审计。',
  ],
  [
    'addon 未生效或覆盖主模组',
    '核对 addon 的 addonfor 是否等于主模组 name，启用顺序中 addon 必须排在主模组之后；关闭 Fluffy 后清理 ModinfoCache.bin、ModPackagesCache.bin 再重扫。',
  ],
  [
    'REFramework 脚本未加载',
    '检查游戏根目录 dinput8.dll、reframework/autorun/ 目录和脚本依赖；只修复被点名的 .lua 脚本并检查 REFramework 日志。',
  ],
  [
    '同一角色又装了其他替换模组导致模型混合',
    '停用其他互斥的同角色替换模组与旧 addon（保留其 ZIP 压缩包），只保留目标主模组 + 对应 addon，然后重新扫描/启用。',
  ],
]

const FLUFFY_PIPELINE = {
  id: 'fluffy_re_engine',
  name: 'RE Engine Native Mesh + Fluffy Mod Manager（RE-Mesh-Editor 路线）',
  maxVerticesPerSubmesh: 65535,
  maxBonesPerVertex: 8,
  supportsFingers: true,
  supportsFaceBones: false,
  targetSkeleton: {
    id: 're4r_re_engine',
    name: 'RE4R RE Engine Humanoid Skeleton',
    maxBones: 120,
    supportsFingers: true,
    supportsFaceBones: false,
    requiredCanonicals: [...RE4R_REQUIRED_CANONICALS],
    targetBones: { ...RE4R_HUMANOID_TARGET_BONES },
  },
  requiredWork: [
    '确认目标角色槽位（cha0..cha6）与 Fluffy Mods 目录；保留游戏原生 .mesh/.mdf2/.tex/.chain 作为基准，不同时覆盖或卸载其他角色底模。',
    '用 RE-Mesh-Editor / RE-Asset-Library 导出并解析目标角色原生 .mesh（版本后缀需匹配当前 RE4R 游戏版本），确认骨架、材质槽和权重上限；将源 PMX/模型转换到目标 RE Engine 骨架并完成蒙皮。',
    '生成 RE Engine 原生 .mesh.<version>、.mdf2.<version>、.tex.<version> 及必要的 .chain/.lua，按 Fluffy 目录结构打成单顶层目录 ZIP，并写入可解析的 modinfo.ini 与说明。',
    '在 Fluffy Mod Manager 重新扫描并启用目标模组；核对启用日志与 installed.ini、游戏目录文件，再交由用户亲自实机测试。',
  ],
  forbiddenV1: [
    '不改写其他角色槽位或全局非角色替换路径（如 deadweight/physics）来冒充角色替换。',
    '不混用 RE6 的 51 骨/MAT3/ARC 路线，不把其他引擎骨架或未验证的二进制写入器套用到 RE4R。',
    '不默认追加未经范围确认的面部 Morph、REFramework 外挂逻辑或额外物理；若需要必须在任务合同中单列并验证。',
    '不删除用户已有 MOD 压缩包、存档或 REFramework；切换角色替换时保留旧包以便切回。',
    '不伪造 .mesh/.mdf2/.tex 版本后缀，不用未经验证的十六进制补丁冒充原生导出。',
  ],
  offlineGates: [
    'ZIP 为单顶层目录，包含可解析的 modinfo.ini；角色文件位于 natives/stm/_chainsaw/character/ch/chaN/ 对应目标前缀下，无其他角色槽位路径。',
    '.mesh/.mdf2/.tex/.chain 文件头与版本后缀符合当前 RE4R 与目标工具导出，可由 RE-Mesh-Editor/Asset-Library 回读。',
    '骨数不超过 maxBones=120，每顶点 ≤8 骨，权重归一化且无未加权有效顶点；每个子网格 ≤65,535 顶点。',
    '材质引用的所有 .tex 路径均存在（含 addon 覆盖后）；如为 addon，addonfor 与主模组 name 匹配且启用顺序在主模组之后。',
    'REFramework 脚本仅放在 reframework/autorun/，依赖在说明中写明；.chain 物理/布料骨骼与碰撞配置保留或按授权调整。',
    '重新解包最终 ZIP 复核路径、文件清单与哈希；如执行安装，核对 installed.ini 段顺序及游戏目录最终文件与 ZIP/addon 覆盖结果一致。',
  ],
  feedbackRules: [
    '一轮只改用户点名的一个问题；保留未涉及文件哈希、顶点、权重与材质差异为 0 的审计。',
    '修改 modinfo.ini、addon 或 REFramework 脚本后必须重新打包并重新解包校验；需要 Fluffy 重扫时先关闭 Fluffy 再清理缓存。',
    '最多 3 轮实机反馈；同一根因连续两次出现、同一问题两轮未修好、连续两次离线构建失败或 30 分钟无新可测产物时停止并回滚/汇报。',
    '用户确认定版后冻结模型与脚本；后续任何改动重新打包、重新扫描并重新校验。',
  ],
  limits: [
    'RE4R 原生骨架与 .mesh 版本随游戏/工具版本变化；单次替换不自动兼容全部服装、过场 LOD 或所有角色。',
    'Fluffy 同一角色替换模组互斥；addon 依赖主模组且按路径覆盖顺序决定最终文件，REFramework 脚本需要对应运行环境。',
    '.chain 物理使用游戏原生系统，MMD 刚体/布料物理不会自动迁移；不承诺所有极端动作无穿模。',
  ],
  feedbackPlaybook: RE4R_FEEDBACK_PLAYBOOK,
}

function makePack(slotNumber) {
  return {
    format: 'fluffy',
    rootPrefix: `natives/STM/_Chainsaw/Character/ch/cha${slotNumber}/`,
    meshExt: '.mesh.221108797',
    mdfExt: '.mdf2.32',
    texExt: '.tex.143221013',
    chainExt: '.chain',
    modinfo: 'modinfo.ini',
    reframeworkDir: 'reframework/autorun/',
    supportsAddon: true,
    supportsReframework: true,
    summary: `Fluffy 标准目录结构：modinfo.ini + natives/STM/_Chainsaw/Character/ch/cha${slotNumber}/...（.mesh/.mdf2/.tex/.chain），可选 addon（addonfor=...）与 REFramework 脚本（reframework/autorun/*.lua）。`,
  }
}

function makeCharacter({ id, zh, en, slotNumber, aliases, focusNote }) {
  const slot = `cha${slotNumber}`
  const pathPrefix = `natives/stm/_chainsaw/character/ch/${slot}/`
  return {
    id,
    zh,
    en,
    slot,
    aliases,
    pathPrefixes: [pathPrefix],
    pack: makePack(slotNumber),
    conflictGroup: `re4r_char_${id}`,
    lessons: [
      `${zh}（${en}）固定映射 ${slot}，文件只写入 ${pathPrefix}；不要混入其他角色槽位（cha0..cha6）。${focusNote}`,
      'Fluffy 同一角色替换模组互斥：启用新底模前先停用旧底模及全部 addon，但保留旧 ZIP 方便切回；不要顺带卸载其他角色替换或全局非角色 MOD。',
      '同一 ZIP 可拆为主模组 + addon（addonfor=<主模组 name>）；addon 必须排在主模组之后启用并用同名路径覆盖主模组。新增/改动压缩包后关闭 Fluffy，必要时删除 ModinfoCache.bin 与 ModPackagesCache.bin 强制重扫。',
      '需要 REFramework 的 addon 或功能把 .lua 放在 reframework/autorun/ 并在说明中写明依赖；REFramework 本体位于游戏根目录（dinput8.dll），不要在切换角色替换时删除。',
      '保留并核对 .chain 物理/布料骨骼与碰撞配置；切换底模后检查目标槽位及 reframework/autorun/ 下没有旧底模残留文件，避免模型/物理混合。',
    ],
  }
}

const RE4R_CHARACTERS = {
  leon: makeCharacter({
    id: 'leon',
    zh: '里昂',
    en: 'Leon',
    slotNumber: RE4R_SLOT_NUMBERS.leon,
    aliases: ['leon', '里昂', 'cha0', 'cha000', 'pl0000'],
    focusNote: '里昂的典型基准前缀为 natives/stm/_chainsaw/character/ch/cha0/。',
  }),
  ashley: makeCharacter({
    id: 'ashley',
    zh: '阿什莉',
    en: 'Ashley',
    slotNumber: RE4R_SLOT_NUMBERS.ashley,
    aliases: ['ashley', '阿什莉', '艾什莉', '阿什丽', 'cha1', 'cha100'],
    focusNote: '阿什莉槽位是 cha1，不能复用里昂的 cha0 路径。',
  }),
  ada: makeCharacter({
    id: 'ada',
    zh: '艾达',
    en: 'Ada',
    slotNumber: RE4R_SLOT_NUMBERS.ada,
    aliases: ['ada', '艾达', '艾妲', 'cha3', 'cha300'],
    focusNote: '艾达槽位是 cha3（不是 cha2），不要与路易斯槽位混淆。',
  }),
  luis: makeCharacter({
    id: 'luis',
    zh: '路易斯',
    en: 'Luis',
    slotNumber: RE4R_SLOT_NUMBERS.luis,
    aliases: ['luis', '路易斯', 'cha2', 'cha200'],
    focusNote: '路易斯槽位是 cha2，不要与艾达的 cha3 混用。',
  }),
  krauser: makeCharacter({
    id: 'krauser',
    zh: '克劳萨',
    en: 'Krauser',
    slotNumber: RE4R_SLOT_NUMBERS.krauser,
    aliases: ['krauser', '克劳萨', '克劳瑟', 'cha4', 'cha400'],
    focusNote: '克劳萨槽位是 cha4。',
  }),
  hunk: makeCharacter({
    id: 'hunk',
    zh: '汉克',
    en: 'Hunk',
    slotNumber: RE4R_SLOT_NUMBERS.hunk,
    aliases: ['hunk', '汉克', '死神汉克', 'cha5', 'cha500'],
    focusNote: '汉克槽位是 cha5。',
  }),
  wesker: makeCharacter({
    id: 'wesker',
    zh: '威斯克',
    en: 'Wesker',
    slotNumber: RE4R_SLOT_NUMBERS.wesker,
    aliases: ['wesker', '威斯克', '阿尔伯特威斯克', 'cha6', 'cha600'],
    focusNote: '威斯克槽位是 cha6。',
  }),
}

// ---------------------------------------------------------------------------
// Target detection helpers
// ---------------------------------------------------------------------------

function entryName(entry) {
  if (typeof entry === 'string') return entry
  if (!entry || typeof entry !== 'object') return ''
  return String(entry.name ?? entry.path ?? entry.fileName ?? entry.filename ?? entry.entryName ?? entry.entry ?? '')
}

function norm(value) {
  return String(value ?? '').normalize('NFKC').toLowerCase()
}

function isAscii(value) {
  return /^[\x00-\x7f]+$/.test(value)
}

function aliasHits(text, alias) {
  const a = norm(alias).trim()
  if (!a) return false
  if (isAscii(a)) {
    const escaped = a.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    return new RegExp(`(?:^|[^a-z0-9])${escaped}(?=$|[^a-z0-9])`).test(text)
  }
  return text.includes(a)
}

function matchAliasInFragment(fragment) {
  if (!fragment) return null
  const text = norm(fragment)
  const hits = []
  for (const id of RE4R_CHARACTER_ORDER) {
    const character = RE4R_CHARACTERS[id]
    for (const alias of character.aliases || []) {
      const normalizedAlias = norm(alias).trim()
      if (!normalizedAlias || !aliasHits(text, normalizedAlias)) continue
      hits.push({
        id,
        length: normalizedAlias.replace(/[\s_\-·•.()[\]（）【】《》：:]/gu, '').length,
        pos: text.lastIndexOf(normalizedAlias),
      })
    }
  }
  if (hits.length === 0) return null
  hits.sort((a, b) => (b.length - a.length) || (b.pos - a.pos))
  return hits[0].id
}

const DIRECTIONAL_KEYWORDS = /(^|[^a-z0-9])(to|for|over|as|replaces?|replaced|replacing|into|onto|instead\s+of)(?=$|[^a-z0-9])/g

function detectTarget(text, entries) {
  if (text != null) {
    const lower = norm(text)

    // Explicit Fluffy / RE4R slot path or chaN identifier.
    const slotMatch = lower.match(/(?:^|[^a-z0-9])cha([0-6])(?=\/|[^0-9]|$)/)
    if (slotMatch) {
      const found = RE4R_CHARACTER_ORDER.find((id) => RE4R_SLOT_NUMBERS[id] === Number(slotMatch[1]))
      if (found) return found
    }

    // Chinese "A 替换 B": target is after "替换".
    const replaceIndex = lower.lastIndexOf('替换')
    if (replaceIndex >= 0) {
      const target = matchAliasInFragment(lower.slice(replaceIndex + 2))
      if (target) return target
    }

    // English directional patterns: "A to B", "A for B", "A over B", "A as B", "A replaces B".
    DIRECTIONAL_KEYWORDS.lastIndex = 0
    const keywordMatches = []
    let match
    while ((match = DIRECTIONAL_KEYWORDS.exec(lower)) !== null) {
      keywordMatches.push(match)
      if (match.index === DIRECTIONAL_KEYWORDS.lastIndex) DIRECTIONAL_KEYWORDS.lastIndex += 1
    }
    for (let i = keywordMatches.length - 1; i >= 0; i -= 1) {
      const m = keywordMatches[i]
      const fragment = lower.slice(m.index + m[0].length)
      const target = matchAliasInFragment(fragment)
      if (target) return target
    }

    const arrow = lower.match(/.*(?:->|=>|→|➜|⟶)/s)
    if (arrow) {
      const target = matchAliasInFragment(lower.slice(arrow[0].length))
      if (target) return target
    }

    const direct = matchAliasInFragment(lower)
    if (direct) return direct
  }

  if (Array.isArray(entries) && entries.length > 0) {
    return inferTargetFromEntries(entries)
  }
  return null
}

function inferTargetFromEntries(entries) {
  if (!Array.isArray(entries) || entries.length === 0) return null
  const scores = Object.fromEntries(RE4R_CHARACTER_ORDER.map((id) => [id, 0]))

  for (const entry of entries) {
    const rawPath = entryName(entry)
    if (!rawPath) continue
    const path = norm(rawPath).replace(/\\/g, '/')

    // Ignore generic non-character-replacement paths (ragdoll/physics packs).
    if (/(?:^|\/)(?:deadweight|dead-weight|dead_weight|physics)(?:\/|$)/.test(path)) continue
    if (/dead[\s_-]*weight/.test(path)) continue

    const strong = path.match(/_chainsaw\/character\/ch\/(cha[0-6])(?=\/|$)/)
    if (strong) {
      const slotNumber = Number(strong[1].replace(/^cha/i, ''))
      const id = RE4R_CHARACTER_ORDER.find((item) => RE4R_SLOT_NUMBERS[item] === slotNumber)
      if (id) scores[id] += 10
      continue
    }

    const weak = path.match(/(?:^|\/)(cha[0-6])(?=\/|[._-]|$)/)
    if (weak) {
      const slotNumber = Number(weak[1].replace(/^cha/i, ''))
      const id = RE4R_CHARACTER_ORDER.find((item) => RE4R_SLOT_NUMBERS[item] === slotNumber)
      if (id) scores[id] += 1
    }
  }

  let best = null
  let bestScore = 0
  for (const id of RE4R_CHARACTER_ORDER) {
    if (scores[id] > bestScore) {
      best = id
      bestScore = scores[id]
    }
  }
  return best
}

/** Resident Evil 4 Remake game profile. */
export const re4rProfile = {
  id: 're4r',
  name: 'Resident Evil 4 Remake',
  zhName: '生化危机4：重制版',
  engine: 'RE Engine',
  aliases: ['re4r', 're4', 're4remake', 'bh4r', '生化4', '生化4重制', '生化危机4', '生化危机4重制版'],
  defaultGameDirs: [
    'D:\\Steam\\steamapps\\common\\RESIDENT EVIL 4  BIOHAZARD RE4',
    'C:\\Program Files (x86)\\Steam\\steamapps\\common\\RESIDENT EVIL 4  BIOHAZARD RE4',
  ],
  defaultFluffyModsDirs: ['D:\\Games\\生化危机mod\\Games\\RE4R\\Mods'],
  supportedModes: ['model'],
  defaultPipeline: 'fluffy_re_engine',
  pipelines: {
    fluffy_re_engine: FLUFFY_PIPELINE,
  },
  characterOrder: [...RE4R_CHARACTER_ORDER],
  characters: RE4R_CHARACTERS,
  requiresMasterForModel: false,
  masterRequirementNote: 'RE4R 默认使用游戏原版角色 .mesh 作为基础（可通过 RE-Asset-Library 提取、经 Fluffy 管理），不依赖单一锁定的社区母版；仍可附加可选的基准/参考包。',
  detectTarget,
  inferTargetFromEntries,
}
