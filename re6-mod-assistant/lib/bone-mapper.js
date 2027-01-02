/**
 * Zero-dependency humanoid skeleton mapping helpers for PMX / MMD -> game rigs.
 *
 * Inspired by CATS Blender Plugin and Dimcirui/Modding-Toolkit's X->Y JSON
 * preset architecture: normalize multilingual source bone names to a canonical
 * humanoid taxonomy, resolve them against a target skeleton, fold extra bones
 * to their nearest mapped ancestor, and emit a serializable mapping preset.
 */

function canonicalEntry(id, category, required = false, side = null, fallbackCanonical = undefined) {
  const entry = { id, category, required, side }
  if (fallbackCanonical) entry.fallbackCanonical = fallbackCanonical
  return entry
}

const CORE_BONE_DEFS = [
  canonicalEntry('root', 'core', true),
  canonicalEntry('hips', 'core', true),
  canonicalEntry('spine', 'core', true),
  canonicalEntry('chest', 'core', true),
  canonicalEntry('upper_chest', 'core', false, null, 'chest'),
  canonicalEntry('neck', 'core', true),
  canonicalEntry('head', 'core', true),
  canonicalEntry('eye_l', 'face', false, 'l', 'head'),
  canonicalEntry('eye_r', 'face', false, 'r', 'head'),
  canonicalEntry('shoulder_l', 'limb', true, 'l'),
  canonicalEntry('upper_arm_l', 'limb', true, 'l'),
  canonicalEntry('lower_arm_l', 'limb', true, 'l'),
  canonicalEntry('hand_l', 'limb', true, 'l'),
  canonicalEntry('shoulder_r', 'limb', true, 'r'),
  canonicalEntry('upper_arm_r', 'limb', true, 'r'),
  canonicalEntry('lower_arm_r', 'limb', true, 'r'),
  canonicalEntry('hand_r', 'limb', true, 'r'),
  canonicalEntry('upper_leg_l', 'limb', true, 'l'),
  canonicalEntry('lower_leg_l', 'limb', true, 'l'),
  canonicalEntry('foot_l', 'limb', true, 'l'),
  canonicalEntry('toe_l', 'limb', false, 'l', 'foot_l'),
  canonicalEntry('upper_leg_r', 'limb', true, 'r'),
  canonicalEntry('lower_leg_r', 'limb', true, 'r'),
  canonicalEntry('foot_r', 'limb', true, 'r'),
  canonicalEntry('toe_r', 'limb', false, 'r', 'foot_r'),
]

const FINGER_TYPES = [
  {
    key: 'thumb',
    local: ['親指', 'おやゆび', '母指', '大拇指', '大指', '拇指'],
    en: ['thumb', 'pollex'],
  },
  {
    key: 'index',
    local: ['人差し指', '人指し指', '人指', '示指', '食指'],
    en: ['index', 'indexfinger'],
  },
  {
    key: 'middle',
    local: ['中指'],
    en: ['middle', 'middlefinger'],
  },
  {
    key: 'ring',
    local: ['薬指', '無名指', '无名指'],
    en: ['ring', 'ringfinger'],
  },
  {
    key: 'pinky',
    local: ['小指', '尾指'],
    en: ['pinky', 'pinkie', 'little', 'littlefinger'],
  },
]

const FINGER_CANONICAL_DEFS = []
for (const type of FINGER_TYPES) {
  for (let phalanx = 1; phalanx <= 3; phalanx += 1) {
    FINGER_CANONICAL_DEFS.push(canonicalEntry(`${type.key}_${phalanx}_l`, 'finger', false, 'l'))
    FINGER_CANONICAL_DEFS.push(canonicalEntry(`${type.key}_${phalanx}_r`, 'finger', false, 'r'))
  }
}

/** All 55 canonical humanoid bone definitions. */
export const CANONICAL_BONES = Object.freeze([...CORE_BONE_DEFS, ...FINGER_CANONICAL_DEFS])
export const CANONICAL_BONE_MAP = Object.freeze(
  Object.fromEntries(CANONICAL_BONES.map((entry) => [entry.id, entry])),
)

// ---------------------------------------------------------------------------
// Alias dictionary
// ---------------------------------------------------------------------------

const DICTIONARY = new Map()

function compactKey(value) {
  return String(value ?? '')
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[\s_\-.+＋·:：/\\|()（）\[\]【】{}<>《》,，、;；]+/gu, '')
}

function addAlias(canonical, alias, label = 'alias', exact = false) {
  if (!canonical || !alias) return
  const key = compactKey(alias)
  if (!key || DICTIONARY.has(key)) return
  DICTIONARY.set(key, {
    canonical,
    confidence: exact ? 'exact' : 'alias',
    matchedRule: `dictionary:${label}:${alias}`,
    alias: String(alias),
  })
}

// Canonical ids are always "exact".
for (const entry of CANONICAL_BONES) {
  addAlias(entry.id, entry.id, 'canonical', true)
}

function addAliases(canonical, aliases, label) {
  for (const alias of aliases) addAlias(canonical, alias, label, false)
}

// --- core / face -----------------------------------------------------------

addAliases('root', [
  '全ての親', 'すべての親', '全親', '总父', '总亲', '根', '根节点', '根骨', 'ルート',
  'master', 'master_root', 'scene_root', 'armature_root', 'root_bone', 'all_parent',
  'allparent', 'bip01 root', 'bip001 root',
], 'ja-zh-en')

addAliases('hips', [
  'センター', 'センタ', '中心', '中心点', '腰', '腰部', 'グルーブ', '下半身', '骨盤',
  '骨盆', 'hips', 'hip', 'pelvis', 'pelvic', 'cog', 'center', 'centre', 'groove',
  'waist', 'hip_root', 'root_hips', 'bip01 pelvis', 'bip01 hips',
], 'ja-zh-en')

addAliases('spine', [
  '上半身', '上半身0', '背骨', '背', '背中', '脊柱', '背脊', '脊梁', 'spine', 'spine0',
  'spine00', 'spine01', 'spine001', 'torso_lower', 'lower_spine', 'spine_lower',
  'spine_01', 'bip01 spine',
], 'ja-zh-en')

addAliases('chest', [
  '上半身2', '胸椎', '胸腔', '胸膛', '胸骨', 'chest', 'chest1', 'spine1', 'spine02',
  'ribcage', 'rib_cage', 'thorax', 'torso_mid', 'mid_spine', 'spine_mid', 'spine_02',
  'bip01 spine1',
], 'ja-zh-en')

addAliases('upper_chest', [
  '上半身3', '胸上', '上胸', '上胸部', 'upper_chest', 'upperchest', 'chest_upper',
  'spine2', 'spine03', 'spine3', 'torso_upper', 'upper_spine', 'spine_upper', 'spine_03',
  'bip01 spine2',
], 'ja-zh-en')

addAliases('neck', [
  '首', '首筋', '脖子', '脖颈', '脖頸', '颈', '颈部', '颈椎', 'neck', 'neck0', 'neck01',
  'neck1', 'neck_01', 'cervical', 'neck_bone',
], 'ja-zh-en')

addAliases('head', [
  '頭', 'あたま', 'ヘッド', '头', '头部', '頭部', '脑袋', '脑壳', 'head', 'head0',
  'head01', 'head_01', 'skull', 'cranium', 'head_bone', '両目', '两眼', '双眼', 'eyes',
], 'ja-zh-en')

addAliases('eye_l', [
  '左目', '左眼', '左眼球', '左瞳', '左瞳孔', 'eye_l', 'l_eye', 'eye_left', 'left_eye',
  'lefteye', 'eyeleft', 'lefteye0', 'left_eye_0', 'l_eye_0', 'eye_l_0', 'eye.l',
], 'ja-zh-en')

addAliases('eye_r', [
  '右目', '右眼', '右眼球', '右瞳', '右瞳孔', 'eye_r', 'r_eye', 'eye_right', 'right_eye',
  'righteye', 'eyeright', 'righteye0', 'right_eye_0', 'r_eye_0', 'eye_r_0', 'eye.r',
], 'ja-zh-en')

// --- limbs -----------------------------------------------------------------

const SIDE_PREFIX = { l: '左', r: '右' }
const SIDE_EN = { l: 'left', r: 'right' }
const SIDE_SHORT = { l: 'l', r: 'r' }
const SIDE_SUFFIX = { l: 'L', r: 'R' }

function addSideAliases(base, cfg) {
  for (const side of ['l', 'r']) {
    const canonical = `${base}_${side}`
    const localPrefix = SIDE_PREFIX[side]
    const enPrefix = SIDE_EN[side]
    const shortPrefix = SIDE_SHORT[side]
    const suffix = SIDE_SUFFIX[side]
    const label = 'ja-zh-en'
    for (const local of cfg.local || []) {
      addAlias(canonical, `${localPrefix}${local}`, label)
    }
    for (const word of cfg.en || []) {
      const variants = [
        `${enPrefix}${word}`,
        `${enPrefix}_${word}`,
        `${shortPrefix}_${word}`,
        `${word}_${shortPrefix}`,
        `${word}.${side}`,
        `${word}_${suffix}`,
        `${word}${suffix}`,
        `${word}_${enPrefix}`,
      ]
      for (const variant of variants) addAlias(canonical, variant, label)
    }
    for (const part of cfg.re || []) {
      addAlias(canonical, `${shortPrefix}_${part}`, 're-engine')
    }
    for (const extra of cfg.extra ? cfg.extra(side) : []) {
      addAlias(canonical, extra, label)
    }
  }
}

addSideAliases('shoulder', {
  local: ['肩', '肩膀', '肩部', '锁骨', '肩胛骨', '肩胛', '肩关节', '肩P', '肩C'],
  en: ['shoulder', 'clavicle', 'collarbone', 'collar', 'shoulderjoint'],
  re: ['arm_clavicle', 'arm_shoulder', 'clavicle'],
})

addSideAliases('upper_arm', {
  local: ['腕', '二の腕', '上腕', '腕捩', '腕捩り', '腕捩1', '腕捩2', '腕捩3', '腕TWIST', '腕ツイスト', '上臂', '大臂', '上臂骨', '大臂骨', '肱骨', '胳膊'],
  en: ['arm', 'upperarm', 'upper_arm', 'humerus', 'arm_upper', 'upper_arm_bone'],
  re: ['arm_humerus', 'arm_upper', 'upperarm'],
})

addSideAliases('lower_arm', {
  local: ['ひじ', '肘', '肘部', '前腕', 'ひじ捩', '肘捩', '小臂', '前臂', '前臂骨', '桡骨', '尺骨', '胳膊肘', '手肘'],
  en: ['forearm', 'lowerarm', 'lower_arm', 'elbow', 'radius', 'ulna', 'forearm_bone'],
  re: ['arm_radius', 'arm_ulna', 'arm_lower', 'forearm'],
})

addSideAliases('hand', {
  local: ['手首', '手', '手腕', '手掌', '手部'],
  en: ['hand', 'wrist', 'palm'],
  re: ['arm_wrist', 'hand_wrist', 'wrist', 'hand'],
})

addSideAliases('upper_leg', {
  local: ['足', '足D', '腿', '大腿', '大腿骨', '股', '股骨', 'もも', '太もも'],
  en: ['thigh', 'upperleg', 'upper_leg', 'upleg', 'femur', 'upperthigh', 'thigh_bone'],
  re: ['leg_femur', 'leg_upper', 'upperleg'],
})

addSideAliases('lower_leg', {
  local: ['ひざ', 'ひざD', '膝', '膝部', '下腿', '小腿', '小腿骨', '胫骨', '脛骨'],
  en: ['calf', 'shin', 'lowerleg', 'lower_leg', 'knee', 'tibia', 'fibula', 'leg', 'shinbone'],
  re: ['leg_tibia', 'leg_lower', 'lowerleg'],
})

addSideAliases('foot', {
  local: ['足首', '足首D', '脚踝', '踝', '脚掌', '足踝', '足掌', '脚', '足部'],
  en: ['foot', 'ankle', 'foot_bone'],
  re: ['leg_ankle', 'ankle'],
})

addSideAliases('toe', {
  local: ['つま先', 'つま先EX', '足先EX', '脚尖', '脚趾', '趾尖', '足尖', '脚趾尖'],
  en: ['toe', 'toes', 'toebase', 'toe_base', 'ball', 'toejoint', 'toe_bone'],
  re: ['leg_ball', 'leg_toe', 'ball'],
})

// Some non-standard Chinese/English names for twist and helper-near bones.
addAliases('upper_arm_l', ['左上臂扭转', '左大臂扭转', 'leftarmtwist', 'lupperarmtwist', 'lupperarmtwist1', 'lupperarmtwist2', 'lupperarmtwist3'], 'twist')
addAliases('upper_arm_r', ['右上臂扭转', '右大臂扭转', 'rightarmtwist', 'rupperarmtwist', 'rupperarmtwist1', 'rupperarmtwist2', 'rupperarmtwist3'], 'twist')
addAliases('lower_arm_l', ['左手捩', '左手捩り', '左手TWIST', '左手ツイスト', '左手捩1', '左手捩2', '左手捩3', 'leftforearmtwist', 'lforearmtwist'], 'twist')
addAliases('lower_arm_r', ['右手捩', '右手捩り', '右手TWIST', '右手ツイスト', '右手捩1', '右手捩2', '右手捩3', 'rightforearmtwist', 'rforearmtwist'], 'twist')

// --- fingers ---------------------------------------------------------------

const PHALANX_NAMES = { 1: 'proximal', 2: 'intermediate', 3: 'distal' }
const PHALANX_NUMBERS = { 1: ['1', '01'], 2: ['2', '02'], 3: ['3', '03'] }

for (const type of FINGER_TYPES) {
  for (const side of ['l', 'r']) {
    const localPrefix = SIDE_PREFIX[side]
    const enPrefix = SIDE_EN[side]
    const shortPrefix = SIDE_SHORT[side]
    const suffix = SIDE_SUFFIX[side]
    const capitalEn = type.en[0].charAt(0).toUpperCase() + type.en[0].slice(1)
    for (let phalanx = 1; phalanx <= 3; phalanx += 1) {
      const canonical = `${type.key}_${phalanx}_${side}`
      const label = 'finger'
      // MMD: thumb is 0/1/2, the other fingers are 1/2/3.
      const mmdDigit = type.key === 'thumb' ? String(phalanx - 1) : String(phalanx)
      const zeroBased = String(phalanx - 1)
      for (const local of type.local) {
        addAlias(canonical, `${localPrefix}${local}${mmdDigit}`, label)
        if (type.key === 'thumb' && ['大拇指', '大指', '拇指'].includes(local)) {
          // Chinese 1-based thumb naming maps 大拇指1..3 directly; Japanese
          // MMD 親指0/1/2 stays 0-based (0 -> thumb_1, 1 -> thumb_2, 2 -> thumb_3).
          addAlias(canonical, `${localPrefix}${local}${phalanx}`, label)
        }
        if (phalanx === 1) addAlias(canonical, `${localPrefix}${local}0`, label)
      }
      for (const en of type.en) {
        for (const num of PHALANX_NUMBERS[phalanx]) {
          addAlias(canonical, `${enPrefix}${en}${num}`, label)
          addAlias(canonical, `${enPrefix}hand${en}${num}`, label)
          addAlias(canonical, `${enPrefix}_hand_${en}_${num}`, label)
          addAlias(canonical, `${en}_${num}_${shortPrefix}`, label)
          addAlias(canonical, `${shortPrefix}_${en}_${num}`, label)
          addAlias(canonical, `${en}_${shortPrefix}_${num}`, label)
          addAlias(canonical, `${en}.${side}.${num}`, label)
          addAlias(canonical, `${en}${num}_${shortPrefix}`, label)
          addAlias(canonical, `${en}${num}.${side}`, label)
          addAlias(canonical, `${en}${num}_${enPrefix}`, label)
        }
        // RE Engine convention: l_hand_index_0 .. l_hand_index_2 (zero-based).
        addAlias(canonical, `${shortPrefix}_hand_${en}_${zeroBased}`, 're-engine')
        if (type.key === 'thumb') {
          // Mixamo thumb is 1-based: LeftHandThumb1..3; zero-based thumb 0..2.
          addAlias(canonical, `${shortPrefix}_hand_thumb_${zeroBased}`, 're-engine')
        }
        // VRM: leftThumbProximal / leftIndexIntermediate / ...
        addAlias(canonical, `${enPrefix}${capitalEn}${PHALANX_NAMES[phalanx]}`, 'vrm')
        addAlias(canonical, `${shortPrefix}_${en}_${PHALANX_NAMES[phalanx]}`, 'vrm')
      }
    }
  }
}

// ---------------------------------------------------------------------------
// Name cleaning / prefix handling
// ---------------------------------------------------------------------------

const NAMESPACE_PREFIX = /^(?:mixamorig\d*|armature|biped|bip0*\d+|bip(?![0-9])|jnt|rig(?!ht)|deform|def|bn)/

function stripNamespacePrefix(compact) {
  let out = compact
  // VRM J_Bip_C_Hips / J_Bip_L_UpperArm / J_Bip_R_Hand; retain L/R so the
  // remaining compact key (lupperarm / rhand / c -> head) matches aliases.
  if (out.startsWith('jbipc')) out = out.slice(5)
  else if (out.startsWith('jbip')) out = out.slice(4)
  // Mixamo mixamorig:RightUpLeg / Bip01 L Thigh / Armature|Hips.
  // Strip at most two namespace layers, and never treat "right..." as "rig...".
  for (let pass = 0; pass < 2; pass += 1) {
    const next = out.replace(NAMESPACE_PREFIX, '')
    if (next === out || !next) break
    out = next
  }
  return out
}

function lookupDictionary(raw) {
  if (raw == null) return null
  const compact = compactKey(raw)
  if (!compact) return null
  const direct = DICTIONARY.get(compact)
  if (direct) {
    return { ...direct, lookupKind: 'dictionary' }
  }
  const stripped = stripNamespacePrefix(compact)
  if (stripped && stripped !== compact) {
    const hit = DICTIONARY.get(stripped)
    if (hit) {
      return {
        ...hit,
        confidence: hit.confidence === 'exact' ? 'alias' : hit.confidence,
        matchedRule: `prefix-strip:${hit.matchedRule}`,
        lookupKind: 'prefix-strip',
      }
    }
    const strippedToo = stripNamespacePrefix(stripped)
    if (strippedToo && strippedToo !== stripped) {
      const hit2 = DICTIONARY.get(strippedToo)
      if (hit2) {
        return {
          ...hit2,
          confidence: 'alias',
          matchedRule: `prefix-strip:${hit2.matchedRule}`,
          lookupKind: 'prefix-strip',
        }
      }
    }
  }
  // Blender duplicate suffixes: upper_arm_l.001 / LeftToeBase.002
  const noDup = compact.replace(/\d{3,}$/, '')
  if (noDup && noDup !== compact) {
    const hit = DICTIONARY.get(noDup) || DICTIONARY.get(stripNamespacePrefix(noDup))
    if (hit) {
      return {
        ...hit,
        confidence: 'fuzzy',
        matchedRule: `fuzzy:duplicate-suffix:${hit.matchedRule}`,
        lookupKind: 'fuzzy',
      }
    }
  }
  return null
}

function detectSide(raw) {
  if (raw == null) return null
  const low = String(raw).normalize('NFKC').trim().replace(/^[+＋]+/, '').toLowerCase()
  if (!low) return null
  if (low.startsWith('左')) return 'l'
  if (low.startsWith('右')) return 'r'

  const compact = compactKey(raw)
  const stripped = stripNamespacePrefix(compact)
  if (/^left(?=[a-z]|$)/.test(stripped) || stripped === 'left') return 'l'
  if (/^right(?=[a-z]|$)/.test(stripped) || stripped === 'right') return 'r'

  const lead = low.match(/^(left|right|l|r)(?:[_\-\s.]+|(?=[a-z]))/)
  if (lead) return lead[1].startsWith('l') ? 'l' : 'r'

  // J_Bip_L_UpperArm / Bip01 L UpperArm / UpperArm_L / thumb.L.001
  const token = low.match(/(?:^|[^a-z])(left|right|l|r)(?=$|[^a-z])/)
  if (token) return token[1].startsWith('l') ? 'l' : 'r'

  const suffixWord = low.match(/(left|right)$/)
  if (suffixWord) return suffixWord[1].startsWith('l') ? 'l' : 'r'
  return null
}

function tokenizeName(raw) {
  return String(raw ?? '')
    .normalize('NFKC')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/([A-Za-z])(\d)/g, '$1 $2')
    .toLowerCase()
    .split(/[^a-z0-9\u3040-\u30ff\u3400-\u9fff]+/u)
    .filter(Boolean)
}

function isCjkText(text) {
  return /[^\x00-\x7f]/.test(text)
}

function hasAnyKeyword(raw, keywords) {
  const low = String(raw ?? '').normalize('NFKC').toLowerCase()
  const compact = compactKey(raw)
  const tokens = tokenizeName(raw)
  for (const keyword of keywords) {
    const kw = String(keyword).normalize('NFKC').toLowerCase()
    if (!kw) continue
    if (isCjkText(kw)) {
      if (compact.includes(kw.replace(/[\s_\-.·:：/\\()（）\[\]【】{}<>《》,，、;；]+/gu, ''))) return keyword
    } else {
      const kwTokens = kw.split(/\s+/).filter(Boolean)
      if (kwTokens.length > 1) {
        if (kwTokens.every((part) => tokens.includes(part) || tokens.some((t) => t.startsWith(part)))) return keyword
      } else {
        if (tokens.some((t) => t === kw || (kw.length >= 4 && t.startsWith(kw)))) return keyword
        if (tokens.some((t) => t === `left${kw}` || t === `right${kw}` || t === `l${kw}` || t === `r${kw}`)) return keyword
        if (kw.length >= 4 && compact.includes(kw)) return keyword
      }
    }
  }
  return null
}

// ---------------------------------------------------------------------------
// Pattern / category detectors
// ---------------------------------------------------------------------------

const HELPER_LITERALS = [
  'mmd_edge_scale', 'mmd_vertex_order', '操作中心', 'ダミー', 'dummy', 'view', 'shadow',
  'control', 'ctrl', 'controller', 'pole', 'target', 'helper', '補助', '辅助', 'ガイド',
  'guide', 'locator', 'empty', 'ignore', 'nondeform', 'non_deform', 'mmd_bone',
  'キャンセル', 'cancel',
]

const HAIR_KEYWORDS = [
  '髪', '发', '髮', '前髪', '後ろ髪', '後髪', '横髪', 'もみあげ', 'ツインテール', 'ツインテ',
  'ポニーテール', 'ポニテ', 'ponytail', 'ahoge', 'アホ毛', 'おさげ', 'braid', 'braids', 'hair', 'hairband', 'bang',
  'bangs', 'fringe', 'sidetail', 'twintail', 'twintails', '辫', '辫子', '刘海', '劉海', '鬓角', '鬢角',
  'cefa', 'houfa', 'qianfa', 'suifa', 'liuhai',
]

const CLOTH_KEYWORDS = [
  'スカート', 'skirt', 'dress', 'ドレス', 'ワンピース', 'sleeve', '袖', '衣', '服', 'cloth', 'clothes', 'clothing',
  'fabric', 'coat', 'コート', 'jacket', 'ジャケット', 'cape', 'cloak', 'マント', 'ribbon', 'リボン', 'tie', 'ネクタイ',
  'bowtie', '帯', 'belt', 'scarf', 'マフラー', 'shirt', 'pants', 'パンツ', 'shorts', 'hood', 'hoodie',
  'frill', 'flounce', 'apron', 'sash', '裙', '裙子', '裙摆', '披风', '披風', '外套', '大衣',
  '上衣', '下装', '裤', '褲', '袜', '襪', '围巾', '圍巾', '领带', '領帶', '领结', '領結', '蝴蝶结', '蝴蝶結',
  'qun', 'qunzi', 'qunbai', 'qunhua', 'qunshi', 'pifeng', 'yaoshi', 'xiongshi',
]

const BREAST_KEYWORDS = [
  '乳', '胸', '胸部', 'おっぱい', 'バスト', 'bust', 'breast', 'breasts', 'boob', 'boobs',
  'oppai', 'jiggle', 'physics', '物理', '揺れ', 'ゆれ', '揺れ骨', '抖动', '摇摆',
]

const TAIL_KEYWORDS = [
  '尻尾', 'しっぽ', '尾', '尾巴', '尾骨', 'tail', 'wing', 'wingbone', '羽', '翼', '翼骨',
  '耳', '耳骨', 'ear', 'ears', '猫耳', '貓耳', '兽耳', '獸耳', '狐耳', '兔耳', 'cat_ear',
  'animal_ear', 'rabbit_ear',
]

const ACCESSORY_KEYWORDS = [
  '武器', 'weapon', 'sword', 'gun', 'rifle', 'pistol', 'prop', '剣', '刀', '銃', '盾',
  'shield', '杖', 'staff', '鞭', '鎌', '弓', 'arrow', '饰', '飾', '装飾', '装饰', '首饰',
  '首飾', '项链', '項鏈', '耳环', '耳環', '耳飾り', 'イヤリング', 'ピアス', '眼鏡', '眼镜', 'glasses', 'hat', '帽',
  'bag', '包', 'acc', 'アクセ', '小物', 'ヘッドホン', 'headphone', 'headphones', '耳机',
  'earring', 'earrings', 'erzhui', 'cefashi', 'necklace', 'bracelet', 'pierce', 'piercing', 'ring_acc',
  'ornament', 'ornaments', 'potion', 'bottle', 'flask', 'kit', 'first aid', 'pouch', 'holster',
  'badge', 'brooch', 'charm', 'pendant', 'crown', 'tiara', 'halo', 'ハロー', '光環', '光环', '光輪',
  '鎖', '链', '鏈', 'mask', '面具', '薬', '药瓶',
]

function isIkLike(raw, compact) {
  const low = String(raw ?? '').normalize('NFKC').toLowerCase()
  if (/(?:^|[^a-z])ik(?=$|[^a-z]|\d)/.test(low)) return true
  if (compact.endsWith('ik')) return true
  if (/(?:^|[^a-z])ik\d+(?=$|[^a-z])/.test(low)) return true
  return false
}

function matchHelper(raw, compact, bone) {
  const flags = Number(bone?.flags)
  if (bone?.isIk === true || (Number.isFinite(flags) && (flags & 0x0020) !== 0)) {
    return { matchedRule: 'helper:flag:ik' }
  }
  const lowerCompact = compact.toLowerCase()
  for (const literal of HELPER_LITERALS) {
    const key = compactKey(literal)
    if (literal === 'dummy' || literal === 'view' || literal === 'shadow' || literal === 'control' ||
        literal === 'ctrl' || literal === 'controller' || literal === 'pole' || literal === 'target' ||
        literal === 'helper' || literal === 'guide' || literal === 'locator' || literal === 'empty' ||
        literal === 'ignore' || literal === 'nondeform' || literal === 'non_deform' || literal === 'mmd_bone') {
      if (hasAnyKeyword(raw, [literal, literal === 'dummy' ? 'ダミー' : literal])) {
        return { matchedRule: `helper:${literal}` }
      }
      if (lowerCompact === key) return { matchedRule: `helper:${literal}` }
    } else if (lowerCompact === key || lowerCompact.includes(key)) {
      return { matchedRule: `helper:${literal}` }
    }
  }
  if (isIkLike(raw, compact)) return { matchedRule: 'helper:ik' }
  // MMD non-deforming "tip" helper bones such as 左手首先 / 左つま先先.
  if (/(?:先|先端)$/u.test(compact)) {
    return { matchedRule: 'helper:suffix:先' }
  }
  return null
}

function matchTwistPattern(raw, compact) {
  const low = String(raw ?? '').normalize('NFKC').toLowerCase()
  if (!/(捩|ねじり|ツイスト|twist)/i.test(low)) return null
  const side = detectSide(raw)
  if (!side) return null
  if (/(手首.*(?:捩|ねじり|ツイスト|twist)|wrist.*twist|hand.*twist)/i.test(low)) {
    return { canonical: `hand_${side}`, matchedRule: `pattern:twist:hand_${side}` }
  }
  if (/(?:腕|上腕|二の腕|上臂|大臂).*(?:捩|ねじり|ツイスト|twist)|(?:捩|ねじり|ツイスト|twist).*(?:腕|上腕|上臂|大臂)/u.test(low) ||
      /(?:arm|humerus|upperarm|upper_arm).*twist|twist.*(?:arm|humerus|upperarm|upper_arm)/i.test(compact)) {
    return { canonical: `upper_arm_${side}`, matchedRule: `pattern:twist:upper_arm_${side}` }
  }
  if (/(?:ひじ|肘|前腕|小臂|前臂).*(?:捩|ねじり|ツイスト|twist)|(?:手捩|手ツイスト|手twist)/u.test(low) ||
      /(?:forearm|lowerarm|lower_arm|elbow|radius|ulna).*twist|twist.*(?:forearm|lowerarm|elbow)/i.test(compact)) {
    return { canonical: `lower_arm_${side}`, matchedRule: `pattern:twist:lower_arm_${side}` }
  }
  return null
}

function findFingerType(raw, compact, tokens) {
  for (const type of FINGER_TYPES) {
    for (const local of type.local) {
      if (compact.includes(local)) return type
    }
    for (const en of type.en) {
      if (tokens.some((token) => token === en)) return type
      if (tokens.some((token) => token.startsWith(en) && (token === `${en}finger` || token.slice(en.length) === 'finger'))) return type
      if (tokens.some((token) => token.startsWith(en) && type.key !== 'ring' && tokens.includes('hand'))) return type
    }
    // HandThumb1 / HandIndex2 etc. have tokens ['left', 'hand', 'thumb', '1'].
    if (tokens.includes('hand') && type.en.some((en) => tokens.some((token) => token.startsWith(en)))) return type
  }
  return null
}

function matchFingerPattern(raw) {
  const low = String(raw ?? '').normalize('NFKC').toLowerCase()
  const compact = compactKey(raw)
  const tokens = tokenizeName(raw)
  const type = findFingerType(raw, compact, tokens)
  if (!type) return null
  const side = detectSide(raw)
  if (!side) return null

  let digit = null
  let phalanx = null
  if (tokens.includes('proximal') || compact.includes('proximal')) phalanx = 1
  else if (tokens.includes('intermediate') || compact.includes('intermediate')) phalanx = 2
  else if (tokens.includes('distal') || compact.includes('distal')) phalanx = 3

  if (phalanx == null) {
    // Ignore a trailing Blender/export duplicate suffix (.001, _002).
    const cleaned = low.replace(/(?:[._\-\s]\d{3,})$/u, '')
    const digitMatch = cleaned.match(/\d+/)
    if (!digitMatch) return null
    const token = digitMatch[0]
    digit = Number(token)
    if (token.length > 1 && token.startsWith('0')) {
      // 01 / 02 / 03 is a 1-based zero-padded phalanx index.
      phalanx = digit
    } else if (type.key === 'thumb') {
      // MMD thumb is 0/1/2; generic 3 is accepted as the tip.
      if (digit === 0) phalanx = 1
      else if (digit === 1) phalanx = 2
      else if (digit === 2) phalanx = 3
      else if (digit === 3) phalanx = 3
    } else if (digit === 0) {
      phalanx = 1
    } else {
      phalanx = digit
    }
  }
  if (!Number.isInteger(phalanx) || phalanx < 1 || phalanx > 3) return null
  const canonical = `${type.key}_${phalanx}_${side}`
  if (!CANONICAL_BONE_MAP[canonical]) return null
  return { canonical, matchedRule: `pattern:finger:${type.key}:${phalanx}:${side}` }
}

function matchSecondary(raw) {
  const lower = String(raw ?? '')
  const compact = compactKey(raw)
  if (!compact && !lower.trim()) return null

  const accessory = hasAnyKeyword(raw, ACCESSORY_KEYWORDS)
  if (accessory) return { category: 'accessory', matchedRule: `secondary:accessory:${accessory}` }

  const hair = hasAnyKeyword(raw, HAIR_KEYWORDS)
  if (hair) return { category: 'hair', matchedRule: `secondary:hair:${hair}` }

  const cloth = hasAnyKeyword(raw, CLOTH_KEYWORDS)
  if (cloth) return { category: 'cloth', matchedRule: `secondary:cloth:${cloth}` }

  const breast = hasAnyKeyword(raw, BREAST_KEYWORDS)
  if (breast) return { category: 'physics', matchedRule: `secondary:physics:${breast}` }

  const tail = hasAnyKeyword(raw, TAIL_KEYWORDS)
  if (tail) return { category: 'physics', matchedRule: `secondary:tail-wing-ear:${tail}` }

  return null
}

function fuzzyDictionary(raw) {
  const compact = compactKey(raw)
  if (!compact) return null
  const stripped = compact.replace(/\d{1,3}$/, '')
  if (!stripped || stripped === compact) return null
  const hit = DICTIONARY.get(stripped) || DICTIONARY.get(stripNamespacePrefix(stripped))
  if (!hit) return null
  return {
    ...hit,
    confidence: 'fuzzy',
    matchedRule: `fuzzy:numeric-suffix:${hit.matchedRule}`,
  }
}

function canonicalResult(hit) {
  const def = CANONICAL_BONE_MAP[hit.canonical]
  if (!def) return null
  return {
    canonical: def.id,
    category: def.category,
    confidence: hit.confidence,
    matchedRule: hit.matchedRule,
  }
}

function classifyRawName(raw, bone) {
  const compact = compactKey(raw)
  if (!compact) {
    return { canonical: null, category: 'unknown', confidence: 'none', matchedRule: 'none' }
  }

  // 1. Exact/alias dictionary lookup first, so canonical names that contain
  //    helper-like substrings (左つま先, 左足先EX, root) map correctly.
  //    A bone literally named "root" that is explicitly flagged IK or
  //    non-deformable is still treated as a DCC helper/control root.
  if (compact === 'root' && (bone?.isIk === true || bone?.isDeformable === false || ((Number(bone?.flags) || 0) & 0x0020) !== 0)) {
    return { canonical: null, category: 'helper', confidence: 'pattern', matchedRule: 'helper:root-control' }
  }
  const dictHit = lookupDictionary(raw)
  if (dictHit) return canonicalResult(dictHit)

  // 2. Explicit helper / IK / non-deforming bones.
  const helper = matchHelper(raw, compact, bone)
  if (helper) {
    return { canonical: null, category: 'helper', confidence: 'pattern', matchedRule: helper.matchedRule }
  }

  // 3. Twist bones fold to the parent limb canonical.
  const twist = matchTwistPattern(raw, compact)
  if (twist) {
    return {
      canonical: twist.canonical,
      category: 'limb',
      confidence: 'pattern',
      matchedRule: twist.matchedRule,
    }
  }

  // 4. Finger patterns (MMD full/half-width digits, Mixamo, VRM, RE Engine).
  const finger = matchFingerPattern(raw)
  if (finger) {
    return {
      canonical: finger.canonical,
      category: 'finger',
      confidence: 'pattern',
      matchedRule: finger.matchedRule,
    }
  }

  // 5. Explicitly non-deformable, unweighted unknown helper bones.
  if (bone && bone.isDeformable === false && !(Number(bone.vertexCount) > 0)) {
    return { canonical: null, category: 'helper', confidence: 'pattern', matchedRule: 'helper:non-deformable' }
  }

  // 6. Secondary / physics / cosmetic bones.
  const secondary = matchSecondary(raw)
  if (secondary) {
    return {
      canonical: null,
      category: secondary.category,
      confidence: 'pattern',
      matchedRule: secondary.matchedRule,
    }
  }

  // 7. Controlled fuzzy fallback (numeric suffixes on an otherwise known name).
  const fuzzy = fuzzyDictionary(raw)
  if (fuzzy) return canonicalResult(fuzzy)

  return { canonical: null, category: 'unknown', confidence: 'none', matchedRule: 'none' }
}

/**
 * Classify a single source bone.
 * @param {{index?: number, name?: string, nameEn?: string, parentIndex?: number, flags?: number,
 *   isIk?: boolean, isDeformable?: boolean, vertexCount?: number, totalWeight?: number}} bone
 * @returns {{canonical: string|null, category: string, confidence: 'exact'|'alias'|'fuzzy'|'pattern'|'none', matchedRule: string}}
 */
export function classifySourceBone(bone) {
  const input = bone && typeof bone === 'object' ? bone : { name: bone }
  const candidates = []
  if (input.name != null && String(input.name).trim() !== '') candidates.push(String(input.name))
  if (input.nameEn != null && String(input.nameEn).trim() !== '' && String(input.nameEn) !== String(input.name)) {
    candidates.push(String(input.nameEn))
  }
  if (candidates.length === 0) {
    return { canonical: null, category: 'unknown', confidence: 'none', matchedRule: 'empty-name' }
  }
  for (const candidate of candidates) {
    const result = classifyRawName(candidate, input)
    if (result.category !== 'unknown' || result.canonical) return result
  }
  return { canonical: null, category: 'unknown', confidence: 'none', matchedRule: 'none' }
}

// ---------------------------------------------------------------------------
// Skeleton mapping
// ---------------------------------------------------------------------------

function asNonNegativeInt(value) {
  const number = Number(value)
  if (!Number.isFinite(number) || number <= 0) return 0
  return Math.floor(number)
}

function getTargetBoneMap(targetSkeleton) {
  const targetBones = targetSkeleton?.targetBones
  if (!targetBones) return new Map()
  if (targetBones instanceof Map) return targetBones
  if (typeof targetBones === 'object') return new Map(Object.entries(targetBones))
  return new Map()
}

function getFallbackChain(canonical) {
  const chain = []
  const seen = new Set([canonical])
  let current = CANONICAL_BONE_MAP[canonical]?.fallbackCanonical
  while (current && !seen.has(current)) {
    seen.add(current)
    chain.push(current)
    current = CANONICAL_BONE_MAP[current]?.fallbackCanonical
  }
  return chain
}

function isCanonicalTargetDefined(canonical, targetSkeleton, targetMap) {
  if (targetMap.has(canonical)) return true
  if (getFallbackChain(canonical).some((fallback) => targetMap.has(fallback))) return true
  const def = CANONICAL_BONE_MAP[canonical]
  if (def?.category === 'finger' && targetSkeleton?.supportsFingers === false) {
    const handCanonical = def.side === 'r' ? 'hand_r' : 'hand_l'
    return targetMap.has(handCanonical) || targetMap.has('hand')
  }
  if (def?.category === 'face' && targetSkeleton?.supportsFaceBones === false) {
    return targetMap.has('head')
  }
  return false
}

function resolveCanonicalTarget(canonical, targetSkeleton, targetMap) {
  if (!canonical) return { targetBone: null, mode: null, fallbackCanonical: null }
  const def = CANONICAL_BONE_MAP[canonical]
  if (!def) return { targetBone: null, mode: null, fallbackCanonical: null }

  if (def.category === 'finger') {
    const side = def.side === 'r' || canonical.endsWith('_r') ? 'r' : 'l'
    const handCanonical = side === 'r' ? 'hand_r' : 'hand_l'
    const handTarget = targetMap.get(handCanonical) ?? targetMap.get('hand') ?? null
    if (targetSkeleton?.supportsFingers === false) {
      return { targetBone: handTarget ?? null, mode: handTarget ? 'finger_fold' : null, fallbackCanonical: handCanonical }
    }
    if (targetMap.has(canonical)) {
      return { targetBone: targetMap.get(canonical), mode: 'direct', fallbackCanonical: null }
    }
    if (handTarget) {
      return { targetBone: handTarget, mode: 'finger_fold', fallbackCanonical: handCanonical }
    }
    return { targetBone: null, mode: null, fallbackCanonical: null }
  }

  if (def.category === 'face') {
    const headTarget = targetMap.get('head') ?? null
    if (targetSkeleton?.supportsFaceBones === false) {
      return { targetBone: headTarget, mode: headTarget ? 'face_fold' : null, fallbackCanonical: 'head' }
    }
    if (targetMap.has(canonical)) {
      return { targetBone: targetMap.get(canonical), mode: 'direct', fallbackCanonical: null }
    }
    if (headTarget) {
      return { targetBone: headTarget, mode: 'face_fold', fallbackCanonical: 'head' }
    }
    return { targetBone: null, mode: null, fallbackCanonical: null }
  }

  if (targetMap.has(canonical)) {
    return { targetBone: targetMap.get(canonical), mode: 'direct', fallbackCanonical: null }
  }
  for (const fallback of getFallbackChain(canonical)) {
    if (targetMap.has(fallback)) {
      return { targetBone: targetMap.get(fallback), mode: 'fallback_canonical', fallbackCanonical: fallback }
    }
  }
  return { targetBone: null, mode: null, fallbackCanonical: null }
}

function safeTargetBoneName(value) {
  if (value == null) return null
  const string = String(value)
  return string.length > 0 ? string : null
}

function buildParentPositions(bones) {
  const indexToPos = new Map()
  for (let pos = 0; pos < bones.length; pos += 1) {
    const rawIndex = Number(bones[pos]?.index)
    const idx = Number.isInteger(rawIndex) ? rawIndex : pos
    if (!indexToPos.has(idx)) indexToPos.set(idx, pos)
  }
  const parents = new Array(bones.length).fill(-1)
  for (let pos = 0; pos < bones.length; pos += 1) {
    const bone = bones[pos] || {}
    const rawParent = bone.parentIndex ?? bone.parent ?? -1
    const parentIndex = Number(rawParent)
    if (!Number.isInteger(parentIndex) || parentIndex < 0) continue
    let parentPos = indexToPos.get(parentIndex)
    if (parentPos === undefined && parentIndex < bones.length && parentIndex !== pos) {
      parentPos = parentIndex
    }
    if (parentPos !== undefined && parentPos !== pos) parents[pos] = parentPos
  }
  return parents
}

function findNearestMappedAncestor(pos, parentPositions, entries) {
  const seen = new Set([pos])
  let current = parentPositions[pos]
  let guard = 0
  const limit = entries.length + 2
  while (current != null && current >= 0 && current < entries.length && !seen.has(current) && guard < limit) {
    seen.add(current)
    guard += 1
    const ancestor = entries[current]
    if (ancestor && ancestor.targetBone) {
      return {
        ancestorIndex: ancestor.sourceIndex,
        ancestorSource: ancestor.sourceName,
        ancestorTarget: ancestor.targetBone,
        ancestorPosition: current,
      }
    }
    current = parentPositions[current]
  }
  return null
}

/**
 * Map a source skeleton (array of bones) against a target skeleton definition.
 *
 * @param {Array<object>} bones
 * @param {{id?: string, name?: string, maxBones?: number, supportsFingers?: boolean,
 *   supportsFaceBones?: boolean, targetBones: Record<string,string>, requiredCanonicals?: string[]}} targetSkeleton
 */
export function mapSkeleton(bones, targetSkeleton) {
  const sourceBones = Array.isArray(bones) ? bones : []
  if (!targetSkeleton || typeof targetSkeleton !== 'object') {
    throw new TypeError('mapSkeleton 需要有效的 targetSkeleton 对象')
  }
  const targetMap = getTargetBoneMap(targetSkeleton)
  const parentPositions = buildParentPositions(sourceBones)

  const entries = sourceBones.map((bone, pos) => {
    const safeBone = bone && typeof bone === 'object' ? bone : { name: bone }
    const rawIndex = Number(safeBone.index)
    const sourceIndex = Number.isInteger(rawIndex) ? rawIndex : pos
    const sourceName = safeBone.name != null ? String(safeBone.name) : (safeBone.nameEn != null ? String(safeBone.nameEn) : `bone_${sourceIndex}`)
    const classification = classifySourceBone(safeBone)
    const vertexCount = asNonNegativeInt(safeBone.vertexCount)
    const totalWeight = safeBone.totalWeight == null ? null : Number(safeBone.totalWeight)

    let targetBone = null
    let mappingMode = null
    let fallbackCanonical = null

    if (classification.canonical) {
      const resolved = resolveCanonicalTarget(classification.canonical, targetSkeleton, targetMap)
      targetBone = safeTargetBoneName(resolved.targetBone)
      mappingMode = resolved.mode
      fallbackCanonical = resolved.fallbackCanonical
      if (!targetBone) mappingMode = 'unresolved'
    }

    let targetBoneForEntry = targetBone
    let status
    if (targetBone) {
      if (mappingMode === 'finger_fold') status = 'folded_finger'
      else if (mappingMode === 'face_fold') status = 'folded_face'
      else if (mappingMode === 'fallback_canonical') status = 'folded_fallback'
      else status = 'mapped'
    } else if (classification.canonical) {
      status = 'unmapped_canonical'
    } else if (classification.category === 'helper') {
      status = 'helper'
    } else if (['hair', 'cloth', 'physics', 'accessory'].includes(classification.category)) {
      status = 'secondary'
    } else {
      status = 'unknown'
    }

    return {
      position: pos,
      index: sourceIndex,
      sourceIndex,
      parentIndex: parentPositions[pos] >= 0 ? (Number.isInteger(Number(sourceBones[parentPositions[pos]]?.index)) ? Number(sourceBones[parentPositions[pos]].index) : parentPositions[pos]) : (Number.isFinite(Number(safeBone.parentIndex)) ? Number(safeBone.parentIndex) : null),
      parentPosition: parentPositions[pos],
      sourceName,
      name: sourceName,
      source: sourceName,
      vertexCount,
      totalWeight,
      canonical: classification.canonical,
      category: classification.category,
      confidence: classification.confidence,
      matchedRule: classification.matchedRule,
      classification,
      targetBone: targetBoneForEntry,
      mappingMode,
      fallbackCanonical,
      status,
      mapped: Boolean(targetBoneForEntry),
      isFoldedFinger: status === 'folded_finger',
      isFoldedFace: status === 'folded_face',
      isTwist: /twist|捩|ツイスト|ねじり/i.test(sourceName) && classification.canonical != null && classification.category === 'limb',
      suggestedAncestorTarget: null,
      suggestedAncestorSource: null,
      suggestedAncestorIndex: null,
      suggestedAncestorPosition: null,
    }
  })

  // Fold secondary, weighted helper, and weighted unknown bones to their nearest mapped ancestor.
  for (const entry of entries) {
    if (entry.targetBone) continue
    const shouldFold = ['secondary', 'unknown', 'unmapped_canonical'].includes(entry.status)
      || (entry.status === 'helper' && entry.vertexCount > 0)
    if (!shouldFold) continue
    const ancestor = findNearestMappedAncestor(entry.position, parentPositions, entries)
    if (ancestor) {
      entry.suggestedAncestorTarget = ancestor.ancestorTarget
      entry.suggestedAncestorSource = ancestor.ancestorSource
      entry.suggestedAncestorIndex = ancestor.ancestorIndex
      entry.suggestedAncestorPosition = ancestor.ancestorPosition
    }
  }

  const directMap = {}
  const foldToAncestorMap = {}
  const secondaryBones = []
  const helperBones = []
  const foldedFingerBones = []
  const foldedFaceBones = []
  const mappedBones = []
  const unknownWeightedBones = []
  const unresolved = []

  for (const entry of entries) {
    if (entry.targetBone) {
      // Direct canonical targets, including rule-folded fingers/face bones
      // that resolve to hand_l/hand_r or head on this target skeleton.
      directMap[entry.sourceName] = entry.targetBone
      mappedBones.push(entry)
      if (entry.status === 'folded_finger') foldedFingerBones.push(entry)
      else if (entry.status === 'folded_face') foldedFaceBones.push(entry)
    } else if (entry.status === 'secondary') {
      secondaryBones.push(entry)
      if (entry.suggestedAncestorTarget) foldToAncestorMap[entry.sourceName] = entry.suggestedAncestorTarget
    } else if (entry.status === 'helper') {
      helperBones.push(entry)
      if (entry.vertexCount > 0 && entry.suggestedAncestorTarget) {
        foldToAncestorMap[entry.sourceName] = entry.suggestedAncestorTarget
      }
    } else if (entry.status === 'unmapped_canonical') {
      if (entry.vertexCount > 0) unknownWeightedBones.push(entry)
      if (!entry.suggestedAncestorTarget) {
        unresolved.push({
          index: entry.sourceIndex,
          source: entry.sourceName,
          sourceName: entry.sourceName,
          category: entry.category,
          canonical: entry.canonical,
          vertexCount: entry.vertexCount,
          reason: 'canonical_target_missing',
        })
      } else {
        foldToAncestorMap[entry.sourceName] = entry.suggestedAncestorTarget
      }
    } else {
      if (entry.suggestedAncestorTarget) {
        foldToAncestorMap[entry.sourceName] = entry.suggestedAncestorTarget
      }
      if (entry.vertexCount > 0) {
        unknownWeightedBones.push(entry)
        if (!entry.suggestedAncestorTarget) {
          unresolved.push({
            index: entry.sourceIndex,
            source: entry.sourceName,
            sourceName: entry.sourceName,
            category: entry.category,
            canonical: entry.canonical,
            vertexCount: entry.vertexCount,
            reason: 'unmapped_weighted_bone',
          })
        }
      }
    }
  }

  unknownWeightedBones.sort((a, b) => (b.vertexCount - a.vertexCount) || (a.position - b.position))
  unresolved.sort((a, b) => (b.vertexCount - a.vertexCount) || (a.index - b.index))

  const weightedEntries = entries.filter((entry) => entry.vertexCount > 0)
  const resolvedCanonicalEntries = entries.filter((entry) => entry.mapped)
  const weightedResolved = weightedEntries.filter((entry) => entry.mapped)

  let directMappedVertices = 0
  let secondaryVertices = 0
  let unknownVertices = 0
  let helperVertices = 0
  let foldableVertices = 0
  for (const entry of entries) {
    if (entry.mapped) {
      directMappedVertices += entry.vertexCount
      foldableVertices += entry.vertexCount
    } else if (entry.status === 'secondary') {
      secondaryVertices += entry.vertexCount
      if (entry.suggestedAncestorTarget) foldableVertices += entry.vertexCount
    } else if (entry.status === 'helper') {
      helperVertices += entry.vertexCount
      if (entry.vertexCount > 0 && entry.suggestedAncestorTarget) foldableVertices += entry.vertexCount
    } else {
      unknownVertices += entry.vertexCount
      if (entry.suggestedAncestorTarget) foldableVertices += entry.vertexCount
    }
  }
  const totalWeightedVertices = directMappedVertices + secondaryVertices + unknownVertices + helperVertices
  const resolvableWeightedBones = weightedEntries.filter((entry) => entry.mapped || Boolean(entry.suggestedAncestorTarget)).length

  const requiredCanonicals = Array.isArray(targetSkeleton.requiredCanonicals)
    ? targetSkeleton.requiredCanonicals.filter((item) => typeof item === 'string')
    : CANONICAL_BONES.filter((entry) => entry.required).map((entry) => entry.id)

  const resolvedCanonicals = new Set(resolvedCanonicalEntries.map((entry) => entry.canonical))
  const requiredTargetsPresent = []
  const requiredTargetsMissing = []
  for (const canonical of requiredCanonicals) {
    const targetDefined = isCanonicalTargetDefined(canonical, targetSkeleton, targetMap)
    const isPresent = resolvedCanonicals.has(canonical) && targetDefined
    if (isPresent) requiredTargetsPresent.push(canonical)
    else requiredTargetsMissing.push(canonical)
  }

  const stats = {
    totalBones: entries.length,
    weightedBones: weightedEntries.length,
    mapped: mappedBones.length - foldedFingerBones.length - foldedFaceBones.length,
    foldedFingers: foldedFingerBones.length,
    foldedFaceBones: foldedFaceBones.length,
    secondaryBones: secondaryBones.length,
    helperBones: helperBones.length,
    unknownWeightedBones,
    coverage: {
      weightedBoneMappedRatio: weightedEntries.length > 0 ? weightedResolved.length / weightedEntries.length : 0,
      weightedBoneResolvableRatio: weightedEntries.length > 0 ? resolvableWeightedBones / weightedEntries.length : 0,
      weightedVertexMappedRatio: totalWeightedVertices > 0 ? directMappedVertices / totalWeightedVertices : 0,
      weightedVertexResolvableRatio: totalWeightedVertices > 0 ? foldableVertices / totalWeightedVertices : 0,
      directMappedVertices,
      secondaryVertices,
      unknownVertices,
      helperVertices,
      foldableVertices,
      totalWeightedVertices,
      requiredTargetsPresent,
      requiredTargetsMissing,
    },
  }

  return {
    targetSkeletonId: targetSkeleton.id ?? null,
    targetSkeletonName: targetSkeleton.name ?? null,
    targetSkeleton,
    bones: entries,
    mappings: entries,
    directMap,
    foldToAncestorMap,
    mappedBones,
    foldedFingerBones,
    foldedFaceBones,
    secondaryBones,
    helperBones,
    unknownWeightedBones,
    unresolved,
    stats,
    summary: stats,
    coverage: stats.coverage,
  }
}

/**
 * Convert a mapping result into a plain JSON-serializable X->Y preset.
 * Bones that resolve to a target bone (direct canonical or capability-folded
 * fingers/face) go into directMap; secondary/unmapped bones folded to their
 * nearest mapped ancestor go into foldToAncestorMap.
 */
export function generateMappingPresetJson(mappingResult) {
  if (!mappingResult || typeof mappingResult !== 'object') {
    throw new TypeError('generateMappingPresetJson 需要 mapSkeleton 的返回对象')
  }
  const targetSkeleton = mappingResult.targetSkeleton || {}
  const directMap = {}
  const foldToAncestorMap = {}
  const unresolved = []

  if (Array.isArray(mappingResult.bones)) {
    for (const entry of mappingResult.bones) {
      const name = entry?.sourceName ?? entry?.name ?? entry?.source
      if (!name) continue
      if (entry.targetBone) {
        directMap[name] = entry.targetBone
      } else if (entry.suggestedAncestorTarget) {
        foldToAncestorMap[name] = entry.suggestedAncestorTarget
      } else if (
        (entry.vertexCount > 0 || entry.status === 'unmapped_canonical') &&
        entry.status !== 'helper'
      ) {
        unresolved.push({
          index: entry.sourceIndex ?? entry.index ?? null,
          source: name,
          sourceName: name,
          category: entry.category ?? 'unknown',
          canonical: entry.canonical ?? null,
          vertexCount: entry.vertexCount ?? 0,
          reason: entry.status === 'unmapped_canonical' ? 'canonical_target_missing' : 'unmapped_weighted_bone',
        })
      }
    }
  } else {
    // Best-effort support for a hand-built minimal mapping result.
    for (const [name, target] of Object.entries(mappingResult.directMap || {})) {
      if (target) directMap[name] = target
    }
    for (const [name, target] of Object.entries(mappingResult.foldToAncestorMap || {})) {
      if (target) foldToAncestorMap[name] = target
    }
    for (const item of Array.isArray(mappingResult.unresolved) ? mappingResult.unresolved : []) {
      unresolved.push(typeof item === 'string' ? { source: item, sourceName: item } : { ...item })
    }
  }

  return {
    sourceFormat: 'pmx',
    targetSkeletonId: mappingResult.targetSkeletonId ?? targetSkeleton.id ?? null,
    targetSkeletonName: mappingResult.targetSkeletonName ?? targetSkeleton.name ?? null,
    directMap,
    foldToAncestorMap,
    unresolved,
  }
}
