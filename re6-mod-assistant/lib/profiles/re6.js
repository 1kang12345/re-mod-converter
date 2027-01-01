/**
 * Resident Evil 6 (MT Framework) game profile.
 *
 * All data in this module is objective game / pipeline metadata. It contains
 * no private project paths, personal master archives, or author-specific data.
 */

function buildCustomFingerTargets() {
  const fingers = ['thumb', 'index', 'middle', 'ring', 'pinky']
  const targets = {}
  for (const finger of fingers) {
    for (let phalanx = 1; phalanx <= 3; phalanx += 1) {
      for (const side of ['l', 'r']) {
        targets[`${finger}_${phalanx}_${side}`] = `${side}_${finger}_${phalanx}`
      }
    }
  }
  return targets
}

const RE6_REQUIRED_CANONICALS = [
  'hips', 'spine', 'chest', 'neck', 'head',
  'shoulder_l', 'upper_arm_l', 'lower_arm_l', 'hand_l',
  'shoulder_r', 'upper_arm_r', 'lower_arm_r', 'hand_r',
  'upper_leg_l', 'lower_leg_l', 'foot_l',
  'upper_leg_r', 'lower_leg_r', 'foot_r',
]

const RE6_COMMON_FEEDBACK_PLAYBOOK = [
  [
    '头发/长后发穿模',
    '仅在用户点名后修改被点名材质：裁短、局部内收/后移，或对下段做随上脊椎的平滑混权；不得影响前发、脸部和服饰。改动必须记录顶点/材质范围。',
  ],
  [
    '肤色不一致/偏色',
    '按用户点名的皮肤 UV 掩码做校准；自发光造成的不一致优先统一调整整张图集亮度，不要先重画肤色或更换 MRL。',
  ],
  [
    '想要“自发光”',
    '先解码图集并测量平均亮度，再按实测目标倍率统一提亮图集；不新增 tEmissionMap，不更换 flat 遮罩，记录调整前后均值。',
  ],
  [
    '裙子/下装穿出',
    '按用户授权做局部下摆随腿权重，或删除裙内隐藏皮肤面；记录受影响材质/顶点数，并证明未涉及区域差异为 0。',
  ],
  [
    '腿环/装饰白圈',
    'Alpha 镂空材质在不透明 MAT3 下会露出白底；经用户授权删除该材质层或按点名方案处理，不能静默切换透明路线。',
  ],
  [
    '手部隐藏支撑 ARC 引用悬空',
    '检查辅助 MRL 的外部贴图路径；换成已验证的 1 材质/4 贴图模板并指向新的 atlas/flat，只改动辅助 MRL，不覆盖身体主体。',
  ],
  [
    '启动报错/缺文件',
    '先做包外依赖审计：检查所有 ARC 内 MRL 引用，不只看 ZIP 文件清单；把依赖路径审计加入构建门禁。',
  ],
]

const RE6_VOICE_RULES = {
  pairingText: 'uPlVoice00..07_veng.arc 依次对应里昂(00)、海伦娜(01)、克里斯(02)、皮尔斯(03)、杰克(04)、雪莉(05)、艾达(06)、特工(07)。语音替换只处理目标角色的英文 _veng 包，其他语言保持不变。',
  // Flat convenience mirrors of the structured defaults below.
  templateReadOnly: true,
  slotCountFromTemplate: true,
  pitchSemitones: 6,
  pitchRatio: 2 ** (6 / 12),
  pitchRatioRounded: 1.414214,
  adpcmSampleRate: 48000,
  targetLufs: -13.6,
  limiterDefaults: {
    ceilingDbfs: -0.18,
    attackMs: 5,
    releaseMs: 50,
    level: false,
    latency: true,
    configurable: true,
  },
  templatePolicy: {
    readOnly: true,
    useTargetCharacterOriginal: true,
    description: '模板必须是目标角色的原版 _veng ARC，而不是其他角色；只读取它的容器、SPC 主头、meta/srd/srq 与槽位索引，不沿用旧语音内容，也不修改模板文件。',
  },
  slotCountPolicy: {
    hardcoded: false,
    source: 'template',
    description: '必须读取目标模板的实际槽数与槽位表，不同角色或版本可能不同，禁止假定固定槽数。',
  },
  pitchCompensation: {
    optional: true,
    semitones: 6,
    ratio: 2 ** (6 / 12),
    ratioRounded: 1.414214,
    description: '可选 +6 半音预补偿：用重采样倍率 2^(6/12)=1.414214 处理源音频，时长同步按比例缩短；不使用该补偿时保持原调。',
  },
  loudness: {
    standard: 'EBU R128',
    targetLufs: -13.6,
    configurable: true,
    description: '按 EBU R128 对齐响度；targetLufs 为可配置默认参考值，输入增益必须根据源音频与目标实测计算，不能写死。',
  },
  limiter: {
    ceilingDbfs: -0.18,
    attackMs: 5,
    releaseMs: 50,
    level: false,
    latency: true,
    configurable: true,
    description: '响度对齐后接限幅器防止削波；以上为可配置默认参数，最终以离线峰值/真峰值校验为准。',
  },
  rebuild: {
    codec: 'ADPCM',
    sampleRate: 48000,
    scope: 'payload-only',
    rebuildFields: ['per-slot ADPCM payload', 'per-slot two length fields'],
    preserveBytes: ['SPC main header', 'slot headers except length fields', 'meta', 'srd', 'srq', 'slot index'],
    description: '只重建每个槽位的 ADPCM 负载与两个长度字段；其余槽头、meta、srd、srq 与槽位索引逐字节保持模板不变。',
  },
  slotDefaults: [
    '常见参考分工（必须以目标模板实际槽表核对）：轻受击 51–54、重受击 55–58、濒死 32 或成片濒死池、死亡 62–67、正常攻击 33–42 循环、开门/持枪瞄准 0/1/2/9/10。',
    '开门/瞄准与死亡池可能共享 9/10 槽；须明确选用角色台词还是统一短音，并写入映射表，避免语义冲突。',
    '“其他”槽位可按事件填入短台词，或改归攻击/受击/濒死池；由用户选择并记录在映射表中，不用长技能台词占用会打断战斗的槽。',
    '命中、受击、死亡优先使用短促原声；长台词只放在不会打断战斗的槽位。',
  ],
  method: [
    '复制目标角色原版 _veng ARC 作为只读模板，读取实际槽数、每槽长度与容器结构。',
    '按槽位/事件分类建立源 WAV -> 模板槽位映射表；每槽按目标时长与语境裁切或补静音。',
    '可选 +6 半音预补偿使用 2^(6/12)=1.414214 重采样倍率；随后按 EBU R128 对齐响度并过限幅器。',
    '将处理后的 48 kHz 音频编码为 ADPCM；封装时只替换每槽 ADPCM 负载和两个长度字段，其余字节保持模板。',
    '输出 ARC 后执行完整离线校验，并在说明/CSV 中记录槽位映射、来源、响度/峰值与解码时长。',
  ],
  verification: [
    '模板文件未被修改；成品可完整解析，全部槽位可解码。',
    '编码格式为 48 kHz ADPCM；SPC 主头、meta、srd、srq 与槽位索引逐字节保持模板。',
    '除每槽长度字段与 ADPCM 负载外，槽头与模板一致。',
    '逐槽比较解码时长与源/目标时长，记录整体响度（LUFS）、峰值、RMS。',
    '与源处理音频做相关性检查；可配置默认阈值 >= 0.85（如有重采样/变调须按处理后源计算）。',
    '记录实际槽数、槽位映射表、源-成品对应关系和可复现的离线校验报告。',
  ],
}

function makePipeline(overrides) {
  return {
    id: overrides.id,
    name: overrides.name,
    maxVerticesPerSubmesh: overrides.maxVerticesPerSubmesh ?? 65535,
    maxBonesPerVertex: overrides.maxBonesPerVertex ?? 4,
    supportsFingers: overrides.supportsFingers ?? false,
    supportsFaceBones: overrides.supportsFaceBones ?? false,
    targetSkeleton: overrides.targetSkeleton,
    requiredWork: overrides.requiredWork,
    forbiddenV1: overrides.forbiddenV1,
    offlineGates: overrides.offlineGates,
    feedbackRules: overrides.feedbackRules,
    limits: overrides.limits,
    feedbackPlaybook: overrides.feedbackPlaybook,
  }
}

const RE6_ADA51_TARGET_BONES = {
  root: 'root',
  hips: 'waist',
  spine: 'spine_0',
  chest: 'spine_1',
  upper_chest: 'spine_2',
  neck: 'neck',
  head: 'head',
  shoulder_l: 'l_clavicle',
  upper_arm_l: 'l_upperarm',
  lower_arm_l: 'l_forearm',
  hand_l: 'l_hand',
  shoulder_r: 'r_clavicle',
  upper_arm_r: 'r_upperarm',
  lower_arm_r: 'r_forearm',
  hand_r: 'r_hand',
  upper_leg_l: 'l_thigh',
  lower_leg_l: 'l_calf',
  foot_l: 'l_foot',
  toe_l: 'l_toe',
  upper_leg_r: 'r_thigh',
  lower_leg_r: 'r_calf',
  foot_r: 'r_foot',
  toe_r: 'r_toe',
}

const RE6_CUSTOM_TARGET_BONES = {
  ...RE6_ADA51_TARGET_BONES,
  ...buildCustomFingerTargets(),
}

const RE6_PIPELINES = {
  ada51: makePipeline({
    id: 'ada51',
    name: '51 骨静态蒙皮 + MAT3 图集（RE6 经典路线）',
    maxVerticesPerSubmesh: 65535,
    maxBonesPerVertex: 4,
    supportsFingers: false,
    supportsFaceBones: false,
    targetSkeleton: {
      id: 're6_ada51',
      name: 'RE6 51-Bone Ada-core',
      maxBones: 51,
      supportsFingers: false,
      supportsFaceBones: false,
      requiredCanonicals: [...RE6_REQUIRED_CANONICALS],
      targetBones: { ...RE6_ADA51_TARGET_BONES },
    },
    requiredWork: [
      '导入主 PMX，抬平 T-pose 并烘焙，按目标肩高定比例，完成手臂/腿链适配，再把真实骨权重语义映射到既有 51 骨 Ada-core。',
      '执行材质白名单并记录丢弃原因表；生成 4096×4096 DXT1 13 mip 图集，套用 MAT3 模板；双面处理后保证每个子网格 ≤65,535 顶点。',
      '沿用同目标已验收母版完成 Code X 写入/重导入与 ARCtool 回读，再从最终 ZIP 解包复核，最后交由用户亲自实机测试。',
    ],
    forbiddenV1: [
      '尾巴缩短、重摆或尾巴专用算法；毛绒卡片/alpha 实体化专项。',
      '追加手指骨、独立手指动画、面部 Morph/表情、MMD 或额外物理。',
      '调色、全局/局部美白、瘦腿、收袖、改饰件、改发型或“顺手变好看”。',
      '换骨架、自创二进制写入器、自创图集/包格式、未经验证的 166 骨路线。',
    ],
    offlineGates: [
      'Code X 重导入 bone_count=51，无错误，显式法线正常。',
      '所有有效子网格 ≤65,535 顶点；权重归一化、0 个未加权顶点、每顶点 ≤4 骨。',
      '单顶层目录；ARC/TEX/modinfo/说明数量与同目标母版一致；ZIP 重新解包再核对。',
      '身体 ARC 内 MOD 与同目标已验收母版一致；隐藏支撑与母版逐字节一致（或只改已审计的辅助 MRL）；Menu 展示槽更新且隐藏备用件保留。',
      '按母版实际材质槽位（例如 7 材质/25 槽）审查贴图 MRL，全部只指向新 atlas/flat；其他角色以母版实际 MRL 清单为准。',
      '图集 TEX 为 4096×4096 DXT1、13 mip，并与导出 DDS 对应。',
    ],
    feedbackRules: [
      '一轮只改用户点名的一个问题；保留未涉及区域顶点/权重/UV/拓扑差异为 0 的审计。',
      '最多 3 轮实机反馈；第 4 轮前重新划范围。',
      '同一根因错误出现两次、同一问题两轮未修好、连续两次离线构建失败、30 分钟无新可测产物：立即停下回滚/汇报。',
      '用户说停/定版/OK/可以/定稿后冻结模型；打包后任何改动都要重新导出、重打包、重新解包校验。',
    ],
    limits: [
      '51 骨 Ada-core 静态蒙皮，不是原版全 LOD、面部 Morph 或独立手指动画；极端动作可能局部穿模。',
      '半透明、高光、表情叠加层通常不纳入不透明 MAT3 路线，必须在材质白名单中显式说明。',
      '只覆盖母版列出的槽位；其他服装/模式外观仍可能是原版。',
    ],
    feedbackPlaybook: RE6_COMMON_FEEDBACK_PLAYBOOK,
  }),
  custom: makePipeline({
    id: 'custom',
    name: '自定义骨架/多材质路线（非 51 骨扩展）',
    maxVerticesPerSubmesh: 65535,
    maxBonesPerVertex: 4,
    supportsFingers: true,
    supportsFaceBones: false,
    targetSkeleton: {
      id: 're6_custom',
      name: 'RE6 Custom Humanoid Skeleton (Finger-aware)',
      maxBones: 120,
      supportsFingers: true,
      supportsFaceBones: false,
      requiredCanonicals: [...RE6_REQUIRED_CANONICALS, 'root', 'upper_chest', 'toe_l', 'toe_r'],
      targetBones: { ...RE6_CUSTOM_TARGET_BONES },
    },
    requiredWork: [
      '先由用户确认自定义骨架、材质槽位、权重上限与目标角色的槽位审计结果，明确它不是默认 51 骨 Ada-core 路线。',
      '导入并整理主 PMX 骨架，映射到自定义目标骨架（含手指）；烘焙 T-pose、统一比例并生成蒙皮权重。',
      '按目标骨架/多材质方案生成图集与材料定义，逐子网格控制 ≤65,535 顶点；离线回读并重新解包最终 ZIP。',
    ],
    forbiddenV1: [
      '不得把自定义路线产物自动宣称为已验证的 51 骨 Ada-core 发行包。',
      '不得在缺少同目标槽位审计时推断角色 ARC 清单或自动出可开工结论。',
      '不得混入未经确认的面部 Morph、额外物理或自创二进制写入器。',
      '不得删除、覆盖或改动非目标槽位与用户既有母版文件。',
    ],
    offlineGates: [
      '目标骨架、骨数上限（maxBones=120）、每顶点 ≤4 骨与每子网格 ≤65,535 顶点均通过离线校验。',
      '手指骨映射完整且权重归一化；0 个未加权有效顶点；未映射的次级骨骼有明确祖先折叠表。',
      '单顶层目录 ZIP 重新解包复核；ARC/TEX/modinfo/说明清单与用户确认的自定义方案一致。',
      '所有材质依赖与 ARC 内 MRL 路径可解析，不引用缺失的外部贴图。',
      '若涉及新骨架或新写入器，必须先在独立样例上完成回读与实机风险确认。',
    ],
    feedbackRules: [
      '每轮只处理一个被点名的问题，并保留未涉及区域零差异审计。',
      '任何骨架/材质/权重方案变更都要重新执行全量离线门禁与最终 ZIP 重新解包校验。',
      '最多 3 轮实机反馈；出现同根因重复错误、两轮未修好或连续离线失败时停止并回滚/汇报。',
      '用户确认定版后冻结方案；后续改动必须重新导出、重打包并重新验证。',
    ],
    limits: [
      '自定义骨架/多材质路线尚未视作 RE6 默认验证路线；其可用性取决于目标角色槽位审计和实际游戏验证。',
      '更灵活的骨架与材质并不自动兼容所有过场、LOD、表情或物理表现。',
      '只覆盖明确列入任务合同的角色与槽位。',
    ],
    feedbackPlaybook: RE6_COMMON_FEEDBACK_PLAYBOOK,
  }),
}

// ---------------------------------------------------------------------------
// Character data (objective game slot facts only)
// ---------------------------------------------------------------------------

const RE6_CHARACTER_ORDER = ['leon', 'helena', 'chris', 'piers', 'jake', 'sherry', 'ada', 'agent']

const RE6_CHARACTERS = {
  leon: {
    id: 'leon',
    zh: '里昂',
    en: 'Leon',
    slot: 'uPl00',
    aliases: ['leon', '里昂', '里昂形态', 'pl00', 'upl00'],
    pack: {
      arcCount: 18,
      texCount: 2,
      totalFiles: 22,
      menu: 'MenuLeon',
      bodyCount: 2,
      supportCount: 8,
      texArcCount: 7,
      bodies: ['uPl00LeonUsa.arc', 'uPl00LeonAsia.arc'],
      support: 'uPl00{Head|HandLeft|HandRight|AcHead}Leon{Usa|Asia} ×8',
      texArcs: 'uPlTex0000_0..2 + uPlTex0010_0..3',
      extras: [],
      summary: '18 ARC = 2 身体(Usa/Asia) + 8 隐藏支撑 + 7 贴图包 + MenuLeon；+2 张新角色 TEX；整包 22 文件（含 modinfo.ini、说明.txt）。',
    },
    sharedMenu: 'MenuLeon 与海伦娜包共用，展示槽会被另一个角色的包覆盖；游戏内身体 ARC 不共用。',
    voice: { index: 0, arc: 'uPlVoice00_veng.arc' },
    lessons: [
      '里昂是 51 骨 Ada-core 的基准目标；18 ARC + 2 张松散 TEX 是多个角色通用的底包口径。',
      '旧里昂包的 MAT3 主材质已经相同；自发光差异主要来自图集亮度，不要先换 MRL 或 flat 遮罩。',
    ],
  },
  helena: {
    id: 'helena',
    zh: '海伦娜',
    en: 'Helena',
    slot: 'uPl01',
    aliases: ['helena', '海伦娜', '海伦', '海伦纳', 'pl01', 'upl01'],
    pack: {
      arcCount: 18,
      texCount: 2,
      totalFiles: 22,
      menu: 'MenuLeon',
      bodyCount: 2,
      supportCount: 8,
      texArcCount: 7,
      bodies: ['uPl01HelenaUsa.arc', 'uPl01HelenaAsia.arc'],
      support: 'uPl01{Head|HandLeft|HandRight|AcHead}Helena{Usa|Asia} ×8',
      texArcs: 'uPlTex0100_0..2 + uPlTex0110_0..3',
      extras: [],
      summary: '18 ARC = 2 身体(Usa/Asia) + 8 隐藏支撑 + 7 贴图包 + MenuLeon；+2 张新角色 TEX；整包 22 文件。',
    },
    sharedMenu: 'MenuLeon 与里昂包共用，展示槽会被另一个角色的包覆盖；游戏内身体 ARC 不共用。',
    voice: { index: 1, arc: 'uPlVoice01_veng.arc' },
    lessons: [
      '角色专属的绕肩后发、收袖、肤色提白等修正不可继承到新角色；只继承骨架、写入器、图集和打包校验方法。',
      '“用户授权范围”只针对被授权的外观预期，不得把临时授权扩散到其他角色。',
    ],
  },
  chris: {
    id: 'chris',
    zh: '克里斯',
    en: 'Chris',
    slot: 'uPl02',
    aliases: ['chris', '克里斯', 'pl02', 'upl02'],
    pack: {
      arcCount: 25,
      texCount: 2,
      totalFiles: 29,
      menu: 'MenuChris',
      bodyCount: 3,
      supportCount: 12,
      texArcCount: 5,
      bodies: ['uPl02ChrisAsia.arc', 'uPl02ChrisBad.arc', 'uPl02ChrisEurope.arc'],
      support: 'uPl02{Head|HandLeft|HandRight|AcHead}Chris{Asia|Bad|Europe} ×12',
      texArcs: 'uPlTex0200_0..4',
      extras: ['e1215.arc', 'e2000.arc', 'e2220.arc', 'e2310.arc'],
      summary: '25 ARC = 3 身体(Asia/Bad/Europe) + 12 隐藏支撑 + 5 贴图包 + 4 个 e* 剧情/章节 ARC + MenuChris；+2 张 TEX；整包 29 文件。',
    },
    sharedMenu: 'MenuChris 与皮尔斯包共用；安装本包会覆盖菜单里皮尔斯的展示，但不会改皮尔斯游戏内身体 ARC。',
    voice: { index: 2, arc: 'uPlVoice02_veng.arc' },
    lessons: [
      '隐藏支撑双手 ARC 内可能有 1 材质/4 贴图辅助 MRL，并引用外部松散纹理；支撑 ARC 内部依赖必须审计，不能只看主体 MRL。',
      '4 个 e* ARC 是克里斯全章节结构的组成部分，其他角色底包不能少；具体哈希/内容仍从同目标母版继承。',
      '旧式第三方案件可能另带十余个 TEX 条目或防跳补丁，不是 51 骨 Ada-core 母版口径。',
    ],
  },
  piers: {
    id: 'piers',
    zh: '皮尔斯',
    en: 'Piers',
    slot: 'uPl03',
    aliases: ['piers', '皮尔斯', 'pl03', 'upl03'],
    pack: {
      arcCount: 24,
      texCount: 2,
      totalFiles: 28,
      menu: 'MenuChris',
      bodyCount: 4,
      supportCount: 16,
      texArcCount: 3,
      bodies: ['uPl03PiersAsia.arc', 'uPl03PiersCanon.arc', 'uPl03PiersEurope.arc', 'uPl03PiersPersonal.arc'],
      support: 'uPl03{Head|HandLeft|HandRight|AcHead}Piers{Asia|Canon|Europe|Personal} ×16',
      texArcs: 'uPlTex0300_0..2',
      extras: [],
      summary: '24 ARC = 4 身体(Asia/Canon/Europe/Personal) + 16 隐藏支撑 + 3 贴图包 + MenuChris；+2 张 TEX；整包 28 文件。',
    },
    sharedMenu: 'MenuChris 与克里斯包共用；安装本包会覆盖菜单里克里斯的展示，但不会改克里斯游戏内身体 ARC。',
    voice: { index: 3, arc: 'uPlVoice03_veng.arc' },
    lessons: [
      '皮尔斯标准底包为 24 ARC，其中 16 个是隐藏支撑；不要套用其他角色更少或更多的支撑口径。',
      '手部支撑 ARC 的辅助 MRL 若引用不存在的外部纹理，会启动报错；应换成已验证的 1 材质/4 贴图模板并指向新 atlas/flat，只改辅助 MRL。',
      '腿环外层贴图若依赖 Alpha 镂空，不透明 MAT3 会多出白圈；经用户授权删除该层或按点名方案处理，不能静默走透明路线。',
      '部分旧参考包可能带重复备份目录、外部作者路径或超量 TEX 条目，只可借鉴槽位结构，不可照搬。',
    ],
  },
  jake: {
    id: 'jake',
    zh: '杰克',
    en: 'Jake',
    slot: 'uPl04',
    aliases: ['jake', '杰克', 'pl04', 'upl04'],
    pack: {
      arcCount: 29,
      texCount: 2,
      totalFiles: 33,
      menu: 'MenuJake',
      bodyCount: 4,
      supportCount: 16,
      texArcCount: 8,
      bodies: ['uPl04JakeAsia.arc', 'uPl04JakeEurope.arc', 'uPl04JakeMonitor.arc', 'uPl04JakeSnow.arc'],
      support: 'uPl04{Head|HandLeft|HandRight|AcHead}Jake{Asia|Europe|Monitor|Snow} ×16',
      texArcs: 'uPlTex0400_0..3 + uPlTex0420_0..3',
      extras: [],
      summary: '29 ARC = 4 身体(Asia/Europe/Monitor/Snow) + 16 隐藏支撑 + 8 贴图包 + MenuJake；+2 张 TEX；整包 33 文件。',
    },
    sharedMenu: 'MenuJake 与雪莉包共用；安装本包会覆盖菜单里雪莉的展示，但不会改雪莉游戏内身体 ARC。',
    voice: { index: 4, arc: 'uPlVoice04_veng.arc' },
    lessons: [
      '杰克的 29 ARC（4 身体 + 16 隐藏支撑 + 8 贴图包 + MenuJake）是已批准的专用例外口径，不是所有角色的通用底包。',
      '可借用同架构母版的 51 骨通用架构，但不能继承其模型、颜色、裁短或自发光参数。',
      '肤色不一致时只对用户点名的 UV 掩码做 R 通道校准；删除悬空饰件、长发静态随上身等专项均需用户反馈后授权，不进第一版。',
    ],
  },
  sherry: {
    id: 'sherry',
    zh: '雪莉',
    en: 'Sherry',
    slot: 'uPl05',
    aliases: ['sherry', '雪莉', '雪梨', 'pl05', 'upl05'],
    pack: {
      arcCount: 29,
      texCount: 2,
      totalFiles: 33,
      menu: 'MenuJake',
      bodyCount: 4,
      supportCount: 16,
      texArcCount: 8,
      bodies: ['uPl05SherryAsia.arc', 'uPl05SherryEurope.arc', 'uPl05SherryMonitor.arc', 'uPl05SherrySnow.arc'],
      support: 'uPl05{Head|HandLeft|HandRight|AcHead}Sherry{Asia|Europe|Monitor|Snow} ×16',
      texArcs: 'uPlTex0500_0..3 + uPlTex0520_0..3',
      extras: [],
      summary: '29 ARC = 4 身体(Asia/Europe/Monitor/Snow) + 16 隐藏支撑 + 8 贴图包 + MenuJake；+2 张 TEX；整包 33 文件。',
    },
    sharedMenu: 'MenuJake 与杰克包共用；安装本包会覆盖菜单里杰克的展示，但不会改杰克游戏内身体 ARC。',
    voice: { index: 5, arc: 'uPlVoice05_veng.arc' },
    lessons: [
      '雪莉 29 ARC 是多个角色可复用的底包架构，但角色专属的头发束带裁短、自发光倍率等不能继承。',
      '交付时应补齐完整 29 ARC 壳、2 张松散 TEX、modinfo 与说明，并把 16 个隐藏支撑逐个哈希核对。',
      '发束带裁短只删除尾部面（不缩放/移动保留顶点），需要在用户点名后才能做。',
    ],
  },
  ada: {
    id: 'ada',
    zh: '艾达',
    en: 'Ada',
    slot: 'uPl06',
    aliases: ['ada', '艾达', '艾妲', 'pl06', 'upl06'],
    pack: {
      arcCount: 9,
      texCount: 2,
      totalFiles: 13,
      menu: 'MenuAda',
      bodyCount: 1,
      supportCount: 4,
      texArcCount: 3,
      bodies: ['uPl06AdaA.arc'],
      support: 'uPl06{Head|HandLeft|HandRight|AcHead}AdaA ×4',
      texArcs: 'uPlTex0600_0..2',
      extras: [],
      summary: '9 ARC = 1 身体(AdaA) + 4 隐藏支撑 + 3 贴图包 + MenuAda；+2 张新角色 TEX；整包 13 文件。部分第三方包可能另带共享辅助 TEX，必须按所选母版逐个清点依赖。',
    },
    sharedMenu: 'MenuAda 为艾达专用展示 ARC。',
    voice: { index: 6, arc: 'uPlVoice06_veng.arc' },
    lessons: [
      '艾达标准底包只有 9 ARC、3 个贴图包、4 个隐藏支撑；不要套用里昂的 18 ARC/7 贴图包口径。',
      '部分包可能多带共享辅助 TEX（例如 17 文件版含 5 张共享辅助 TEX），而 12 文件版只有 2 张自有 TEX；选定母版后先清点实际依赖，不照搬多余 TEX。',
      '不完整的旧包（如仅 7 ARC 且含 MaterialNames/ShapeKeys 的研究件）不是可发布成品包。',
    ],
  },
  agent: {
    id: 'agent',
    zh: '特工',
    en: 'Agent',
    slot: 'uPl07',
    aliases: ['agent', '特工', '特工agent', 'pl07', 'upl07'],
    pack: null,
    sharedMenu: '尚无经核验的特工模型替换槽位清单，不能推断特工的身体 ARC、隐藏支撑数量或 Menu ARC。',
    voice: { index: 7, arc: 'uPlVoice07_veng.arc' },
    lessons: [
      '特工只有语音槽位可确认：uPlVoice07_veng.arc（index 07）。',
      '模型替换缺少同目标已验收母版与槽位审计，不能自动输出可开工方案；必须先由用户指定同目标定版/母版或批准借用并补齐槽位审计。',
    ],
  },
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

function matchAliasInFragment(fragment, characters, characterOrder) {
  if (!fragment) return null
  const text = norm(fragment)
  const hits = []
  for (const id of characterOrder) {
    const character = characters[id]
    if (!character) continue
    for (const alias of character.aliases || []) {
      const normalizedAlias = norm(alias).trim()
      if (!normalizedAlias || !aliasHits(text, normalizedAlias)) continue
      const rawPos = text.lastIndexOf(normalizedAlias)
      hits.push({
        id,
        length: normalizedAlias.replace(/[\s_\-·•.()[\]（）【】《》：:]/gu, '').length,
        pos: rawPos,
      })
    }
  }
  if (hits.length === 0) return null
  hits.sort((a, b) => (b.length - a.length) || (b.pos - a.pos))
  return hits[0].id
}

function characterBySlotIndex(index, characters, characterOrder) {
  for (const id of characterOrder) {
    const slot = characters[id]?.slot
    if (!slot) continue
    const number = Number(String(slot).replace(/^uPl/i, ''))
    if (number === index) return id
  }
  return null
}

function characterByVoiceIndex(index, characters, characterOrder) {
  for (const id of characterOrder) {
    if (characters[id]?.voice?.index === index) return id
  }
  return null
}

const DIRECTIONAL_KEYWORDS = /(^|[^a-z0-9])(to|for|over|as|replaces?|replaced|replacing|into|onto|instead\s+of)(?=$|[^a-z0-9])/g

function detectTarget(text, entries) {
  if (text != null) {
    const lower = norm(text)
    // 1. Explicit RE6 voice / model slots anywhere in the text.
    const voiceMatch = lower.match(/uplvoice(0[0-7])(?![0-9])/)
    if (voiceMatch) {
      const target = characterByVoiceIndex(Number(voiceMatch[1]), RE6_CHARACTERS, RE6_CHARACTER_ORDER)
      if (target) return target
    }
    const slotMatch = lower.match(/upl(0[0-7])(?![0-9])/)
    if (slotMatch) {
      const target = characterBySlotIndex(Number(slotMatch[1]), RE6_CHARACTERS, RE6_CHARACTER_ORDER)
      if (target) return target
    }

    // 2. Chinese "A 替换 B": target is the part after "替换".
    const replaceIndex = lower.lastIndexOf('替换')
    if (replaceIndex >= 0) {
      const target = matchAliasInFragment(lower.slice(replaceIndex + 2), RE6_CHARACTERS, RE6_CHARACTER_ORDER)
      if (target) return target
    }

    // 3. English patterns: "A to B", "A for B", "A over B", "A as B", "A replaces B".
    //    The target is always the alias after the keyword.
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
      const target = matchAliasInFragment(fragment, RE6_CHARACTERS, RE6_CHARACTER_ORDER)
      if (target) return target
    }

    // 4. Arrow notation: "source -> target" / "source => target".
    const arrow = lower.match(/.*(?:->|=>|→|➜|⟶)/s)
    if (arrow) {
      const target = matchAliasInFragment(lower.slice(arrow[0].length), RE6_CHARACTERS, RE6_CHARACTER_ORDER)
      if (target) return target
    }

    // 5. Plain alias match in the whole text.
    const direct = matchAliasInFragment(lower, RE6_CHARACTERS, RE6_CHARACTER_ORDER)
    if (direct) return direct
  }

  if (Array.isArray(entries) && entries.length > 0) {
    return inferTargetFromEntries(entries)
  }
  return null
}

function inferTargetFromEntries(entries) {
  if (!Array.isArray(entries) || entries.length === 0) return null
  const scores = Object.fromEntries(RE6_CHARACTER_ORDER.map((id) => [id, 0]))

  const menuGroups = new Map()
  for (const id of RE6_CHARACTER_ORDER) {
    const menu = RE6_CHARACTERS[id]?.pack?.menu
    if (!menu) continue
    const key = norm(menu)
    if (!menuGroups.has(key)) menuGroups.set(key, [])
    menuGroups.get(key).push(id)
  }

  for (const entry of entries) {
    const rawPath = entryName(entry)
    if (!rawPath) continue
    const path = norm(rawPath).replace(/\\/g, '/')
    const basename = path.slice(path.lastIndexOf('/') + 1)

    const voiceMatch = basename.match(/uplvoice(0[0-7])(?![0-9])/) || path.match(/uplvoice(0[0-7])(?![0-9])/)
    if (voiceMatch) {
      const id = characterByVoiceIndex(Number(voiceMatch[1]), RE6_CHARACTERS, RE6_CHARACTER_ORDER)
      if (id) scores[id] += 1
      continue
    }

    let menuHit = false
    for (const [menuKey, ids] of menuGroups.entries()) {
      if (basename.includes(menuKey) || path.includes(`/${menuKey}.`)) {
        for (const id of ids) scores[id] += 0.25
        menuHit = true
        break
      }
    }
    if (menuHit) continue

    const baseMatch = basename.match(/upl(0[0-7])(?![0-9])/) || path.match(/upl(0[0-7])(?![0-9])/)
    if (baseMatch) {
      const id = characterBySlotIndex(Number(baseMatch[1]), RE6_CHARACTERS, RE6_CHARACTER_ORDER)
      if (!id) continue
      const name = baseMatch === null ? '' : basename
      const inBasename = basename.match(/upl(0[0-7])(?![0-9])/)
      const isArc = /\.arc$/i.test(basename)
      const isSupport = /upl0[0-7](?:head|handleft|handright|achead)/i.test(name)
      if (inBasename && isArc) scores[id] += isSupport ? 4 : 10
      else scores[id] += 0.5
    }
  }

  let best = null
  let bestScore = 0
  for (const id of RE6_CHARACTER_ORDER) {
    if (scores[id] > bestScore) {
      best = id
      bestScore = scores[id]
    }
  }
  return best
}

/** Resident Evil 6 game profile. */
export const re6Profile = {
  id: 're6',
  name: 'Resident Evil 6',
  zhName: '生化危机6',
  engine: 'MT Framework',
  aliases: ['re6', 'bh6', 'resident evil 6', '生化6', '生化危机6'],
  defaultGameDirs: [
    'D:\\Steam\\steamapps\\common\\Resident Evil 6',
    'C:\\Program Files (x86)\\Steam\\steamapps\\common\\Resident Evil 6',
  ],
  supportedModes: ['model', 'voice'],
  defaultPipeline: 'ada51',
  pipelines: RE6_PIPELINES,
  characterOrder: [...RE6_CHARACTER_ORDER],
  characters: RE6_CHARACTERS,
  voiceRules: RE6_VOICE_RULES,
  requiresMasterForModel: true,
  masterRequirementNote: 'RE6 模型替换默认需要同目标已验收母版/槽位审计；用户可通过 --master 传入母版，或放入 masters.json 注册表，或放入本地 examples/ 目录。',
  detectTarget,
  inferTargetFromEntries,
}
