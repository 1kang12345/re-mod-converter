/**
 * Game profile registry: built-in RE6 / RE4R profiles plus safe, optional
 * custom profiles loaded from <dataDir>/profiles/*.json.
 */
import fs from 'node:fs'
import path from 'node:path'
import { re6Profile } from './re6.js'
import { re4rProfile } from './re4r.js'

export const BUILTIN_PROFILES = {
  re6: re6Profile,
  re4r: re4rProfile,
}

function norm(value) {
  return String(value ?? '').normalize('NFKC').trim().toLowerCase()
}

function entryName(entry) {
  if (typeof entry === 'string') return entry
  if (!entry || typeof entry !== 'object') return ''
  return String(entry.name ?? entry.path ?? entry.fileName ?? entry.filename ?? entry.entryName ?? entry.entry ?? '')
}

function isAscii(value) {
  return /^[\x00-\x7f]+$/.test(value)
}

function aliasHits(text, alias) {
  const a = norm(alias)
  if (!a) return false
  if (isAscii(a)) {
    const escaped = a.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    return new RegExp(`(?:^|[^a-z0-9])${escaped}(?=$|[^a-z0-9])`).test(text)
  }
  return text.includes(a)
}

function uniqueStrings(values) {
  const out = []
  const seen = new Set()
  for (const value of values) {
    if (typeof value !== 'string') continue
    const trimmed = value.trim()
    if (!trimmed) continue
    const key = norm(trimmed)
    if (seen.has(key)) continue
    seen.add(key)
    out.push(trimmed)
  }
  return out
}

function normalizeCustomTargetSkeleton(rawSkeleton, profileId, pipelineId) {
  if (!rawSkeleton || typeof rawSkeleton !== 'object' || Array.isArray(rawSkeleton)) return undefined
  const targetBones = {}
  if (rawSkeleton.targetBones && typeof rawSkeleton.targetBones === 'object' && !Array.isArray(rawSkeleton.targetBones)) {
    for (const [canonical, target] of Object.entries(rawSkeleton.targetBones)) {
      if (target != null && String(target).length > 0) targetBones[canonical] = String(target)
    }
  }
  return {
    ...rawSkeleton,
    id: rawSkeleton.id ? String(rawSkeleton.id) : `${profileId}_${pipelineId}`,
    name: rawSkeleton.name ? String(rawSkeleton.name) : pipelineId,
    maxBones: Number.isFinite(Number(rawSkeleton.maxBones)) ? Number(rawSkeleton.maxBones) : 120,
    supportsFingers: Boolean(rawSkeleton.supportsFingers),
    supportsFaceBones: Boolean(rawSkeleton.supportsFaceBones),
    targetBones,
    requiredCanonicals: Array.isArray(rawSkeleton.requiredCanonicals)
      ? rawSkeleton.requiredCanonicals.filter((item) => typeof item === 'string')
      : [],
  }
}

function normalizeCustomPipeline(rawPipeline, profileId, pipelineKey) {
  if (!rawPipeline || typeof rawPipeline !== 'object' || Array.isArray(rawPipeline)) return null
  const id = rawPipeline.id ? String(rawPipeline.id) : String(pipelineKey)
  return {
    ...rawPipeline,
    id,
    name: rawPipeline.name ? String(rawPipeline.name) : id,
    maxVerticesPerSubmesh: Number.isFinite(Number(rawPipeline.maxVerticesPerSubmesh))
      ? Number(rawPipeline.maxVerticesPerSubmesh)
      : 65535,
    maxBonesPerVertex: Number.isFinite(Number(rawPipeline.maxBonesPerVertex))
      ? Number(rawPipeline.maxBonesPerVertex)
      : 4,
    supportsFingers: Boolean(rawPipeline.supportsFingers),
    supportsFaceBones: Boolean(rawPipeline.supportsFaceBones),
    targetSkeleton: normalizeCustomTargetSkeleton(rawPipeline.targetSkeleton, profileId, id),
    requiredWork: Array.isArray(rawPipeline.requiredWork) ? rawPipeline.requiredWork.filter((item) => typeof item === 'string') : [],
    forbiddenV1: Array.isArray(rawPipeline.forbiddenV1) ? rawPipeline.forbiddenV1.filter((item) => typeof item === 'string') : [],
    offlineGates: Array.isArray(rawPipeline.offlineGates) ? rawPipeline.offlineGates.filter((item) => typeof item === 'string') : [],
    feedbackRules: Array.isArray(rawPipeline.feedbackRules) ? rawPipeline.feedbackRules.filter((item) => typeof item === 'string') : [],
    limits: Array.isArray(rawPipeline.limits) ? rawPipeline.limits.filter((item) => typeof item === 'string') : [],
    feedbackPlaybook: Array.isArray(rawPipeline.feedbackPlaybook) ? rawPipeline.feedbackPlaybook : [],
  }
}

function normalizeCustomCharacters(rawCharacters) {
  const characters = {}
  if (!rawCharacters || typeof rawCharacters !== 'object' || Array.isArray(rawCharacters)) return characters
  for (const [key, value] of Object.entries(rawCharacters)) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) continue
    const id = value.id != null ? String(value.id) : String(key)
    if (!id) continue
    const en = value.en != null ? String(value.en) : (value.nameEn != null ? String(value.nameEn) : id)
    const zh = value.zh != null ? String(value.zh) : (value.zhName != null ? String(value.zhName) : (value.nameZh != null ? String(value.nameZh) : id))
    characters[id] = {
      ...value,
      id,
      zh,
      en,
      slot: value.slot != null ? String(value.slot) : '',
      aliases: uniqueStrings([
        id,
        en,
        zh,
        ...(Array.isArray(value.aliases) ? value.aliases : []),
      ]),
      conflictGroup: value.conflictGroup != null ? String(value.conflictGroup) : `${id}`,
      lessons: Array.isArray(value.lessons) ? value.lessons.filter((item) => typeof item === 'string') : [],
    }
  }
  return characters
}

function matchCustomAliasInFragment(fragment, profile) {
  if (!fragment) return null
  const text = norm(fragment)
  const order = profile.characterOrder || Object.keys(profile.characters || {})
  const hits = []
  for (const id of order) {
    const character = profile.characters?.[id] || profile.characters?.[Object.keys(profile.characters || {}).find((key) => norm(key) === norm(id))]
    if (!character) continue
    const aliases = uniqueStrings([
      id,
      character.id,
      character.en,
      character.zh,
      character.slot,
      ...(Array.isArray(character.aliases) ? character.aliases : []),
    ])
    for (const alias of aliases) {
      if (!aliasHits(text, alias)) continue
      const normalizedAlias = norm(alias)
      hits.push({
        id: profile.characters?.[id] ? id : character.id,
        length: normalizedAlias.replace(/[\s_\-·•.()[\]（）【】《》：:]/gu, '').length,
        pos: text.lastIndexOf(normalizedAlias),
      })
    }
  }
  if (hits.length === 0) return null
  hits.sort((a, b) => (b.length - a.length) || (b.pos - a.pos))
  return hits[0].id
}

function normalizeEntryList(entries) {
  return Array.isArray(entries) ? entries : []
}

function genericDetectTarget(text, entries, profile) {
  if (text != null) {
    const lower = norm(text)
    const replaceIndex = lower.lastIndexOf('替换')
    if (replaceIndex >= 0) {
      const target = matchCustomAliasInFragment(lower.slice(replaceIndex + 2), profile)
      if (target) return target
    }
    const keywordRegex = /(^|[^a-z0-9])(to|for|over|as|replaces?|replaced|replacing|into|onto|instead\s+of)(?=$|[^a-z0-9])/g
    const matches = []
    let match
    while ((match = keywordRegex.exec(lower)) !== null) {
      matches.push(match)
      if (match.index === keywordRegex.lastIndex) keywordRegex.lastIndex += 1
    }
    for (let i = matches.length - 1; i >= 0; i -= 1) {
      const m = matches[i]
      const target = matchCustomAliasInFragment(lower.slice(m.index + m[0].length), profile)
      if (target) return target
    }
    const arrow = lower.match(/.*(?:->|=>|→|➜|⟶)/s)
    if (arrow) {
      const target = matchCustomAliasInFragment(lower.slice(arrow[0].length), profile)
      if (target) return target
    }
    const direct = matchCustomAliasInFragment(lower, profile)
    if (direct) return direct
  }
  if (Array.isArray(entries) && entries.length > 0) {
    return profile.inferTargetFromEntries(entries)
  }
  return null
}

function genericInferTargetFromEntries(entries, profile) {
  const list = normalizeEntryList(entries)
  if (list.length === 0) return null
  const order = profile.characterOrder || Object.keys(profile.characters || {})
  const scores = {}
  for (const id of order) scores[id] = 0
  for (const entry of list) {
    const rawPath = norm(entryName(entry)).replace(/\\/g, '/')
    if (!rawPath) continue
    for (const id of order) {
      const character = profile.characters?.[id]
      if (!character) continue
      const tokens = uniqueStrings([id, character.en, character.zh, character.slot, ...(character.aliases || [])])
      for (const token of tokens) {
        const t = norm(token)
        if (!t) continue
        if (isAscii(t)) {
          if (aliasHits(rawPath, t)) scores[id] += t.startsWith('cha') || t.startsWith('upl') || /^\d+$/.test(t) ? 4 : 2
        } else if (rawPath.includes(t)) {
          scores[id] += 2
        }
      }
    }
  }
  let best = null
  let bestScore = 0
  for (const id of order) {
    if ((scores[id] || 0) > bestScore) {
      best = id
      bestScore = scores[id]
    }
  }
  return best
}

function normalizeCustomProfile(raw, filePath) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const fileBase = path.basename(filePath, path.extname(filePath))
  const id = String(raw.id != null && String(raw.id).trim() ? raw.id : fileBase).trim().toLowerCase()
  if (!id) return null

  const pipelines = {}
  if (raw.pipelines && typeof raw.pipelines === 'object' && !Array.isArray(raw.pipelines)) {
    for (const [key, value] of Object.entries(raw.pipelines)) {
      const normalizedPipeline = normalizeCustomPipeline(value, id, key)
      if (normalizedPipeline) pipelines[normalizedPipeline.id] = normalizedPipeline
    }
  }
  const characters = normalizeCustomCharacters(raw.characters)
  const characterOrder = Array.isArray(raw.characterOrder)
    ? raw.characterOrder.filter((item) => typeof item === 'string')
    : Object.keys(characters)
  const pipelineKeys = Object.keys(pipelines)
  const defaultPipeline = raw.defaultPipeline && typeof raw.defaultPipeline === 'string'
    ? raw.defaultPipeline
    : (pipelineKeys[0] ?? null)

  const aliases = uniqueStrings([
    id,
    ...(Array.isArray(raw.aliases) ? raw.aliases : []),
  ])

  const profile = {
    ...raw,
    id,
    name: raw.name ? String(raw.name) : id,
    zhName: raw.zhName ? String(raw.zhName) : (raw.zh ? String(raw.zh) : (raw.name ? String(raw.name) : id)),
    engine: raw.engine ? String(raw.engine) : 'custom',
    aliases,
    defaultGameDirs: uniqueStrings(Array.isArray(raw.defaultGameDirs) ? raw.defaultGameDirs : []),
    defaultFluffyModsDirs: uniqueStrings(Array.isArray(raw.defaultFluffyModsDirs) ? raw.defaultFluffyModsDirs : []),
    supportedModes: Array.isArray(raw.supportedModes) && raw.supportedModes.length > 0
      ? raw.supportedModes.filter((item) => typeof item === 'string')
      : ['model'],
    defaultPipeline,
    pipelines,
    characterOrder,
    characters,
    requiresMasterForModel: raw.requiresMasterForModel === true,
    masterRequirementNote: raw.masterRequirementNote ? String(raw.masterRequirementNote) : '',
  }

  // JSON custom profiles cannot carry functions; attach generic detectors if absent.
  if (typeof raw.detectTarget === 'function') {
    profile.detectTarget = raw.detectTarget
  } else {
    profile.detectTarget = function detectTarget(text, entries) {
      return genericDetectTarget(text, entries, profile)
    }
  }
  if (typeof raw.inferTargetFromEntries === 'function') {
    profile.inferTargetFromEntries = raw.inferTargetFromEntries
  } else {
    profile.inferTargetFromEntries = function inferTargetFromEntries(entries) {
      return genericInferTargetFromEntries(entries, profile)
    }
  }
  return profile
}

/**
 * Load optional custom profiles from <dataDir>/profiles/*.json.
 * Missing directory is ignored; unreadable files / invalid JSON are skipped
 * with a warning (and recorded on the returned array's `warnings` property).
 *
 * @param {string} dataDir
 * @returns {Array<object>}
 */
export function loadCustomProfiles(dataDir) {
  const profiles = []
  const warnings = []
  const warn = (message) => {
    warnings.push(message)
    console.warn(`[profiles] ${message}`)
  }
  if (typeof dataDir !== 'string' || dataDir.trim() === '') {
    Object.defineProperty(profiles, 'warnings', { value: warnings, enumerable: false })
    return profiles
  }
  const profilesDir = path.join(dataDir, 'profiles')
  let entries
  try {
    entries = fs.readdirSync(profilesDir, { withFileTypes: true })
  } catch (error) {
    if (error && (error.code === 'ENOENT' || error.code === 'ENOTDIR')) {
      Object.defineProperty(profiles, 'warnings', { value: warnings, enumerable: false })
      return profiles
    }
    warn(`无法读取自定义配置目录 ${profilesDir}：${error?.message || error}`)
    Object.defineProperty(profiles, 'warnings', { value: warnings, enumerable: false })
    return profiles
  }

  const files = entries
    .filter((entry) => entry && (entry.isFile?.() ?? false) && /\.json$/i.test(entry.name))
    .map((entry) => entry.name)
    .sort((a, b) => a.localeCompare(b))

  const seenIds = new Set(Object.keys(BUILTIN_PROFILES))
  for (const fileName of files) {
    const filePath = path.join(profilesDir, fileName)
    let parsed
    try {
      const text = fs.readFileSync(filePath, 'utf8').replace(/^\uFEFF/u, '')
      parsed = JSON.parse(text)
    } catch (error) {
      warn(`跳过无效的自定义配置 ${fileName}：${error?.message || error}`)
      continue
    }
    let profile
    try {
      profile = normalizeCustomProfile(parsed, filePath)
    } catch (error) {
      warn(`跳过无法规范化的自定义配置 ${fileName}：${error?.message || error}`)
      continue
    }
    if (!profile) {
      warn(`跳过无效的自定义配置 ${fileName}：文件必须包含 JSON 对象`)
      continue
    }
    if (seenIds.has(norm(profile.id))) {
      warn(`跳过重复/冲突的自定义配置 ${fileName}：id "${profile.id}" 已存在`)
      continue
    }
    seenIds.add(norm(profile.id))
    profiles.push(profile)
  }

  Object.defineProperty(profiles, 'warnings', { value: warnings, enumerable: false })
  return profiles
}

/**
 * Return all available profiles (built-in + valid custom profiles).
 * @param {string} [dataDir]
 * @returns {Array<object>}
 */
export function listProfiles(dataDir) {
  return [...Object.values(BUILTIN_PROFILES), ...loadCustomProfiles(dataDir)]
}

/**
 * Resolve a profile by id, display name, Chinese name, or alias.
 * @param {string} [gameInput='re6']
 * @param {string} [dataDir]
 * @returns {object}
 */
export function getProfile(gameInput = 're6', dataDir) {
  const profiles = listProfiles(dataDir)
  const rawInput = gameInput == null || String(gameInput).trim() === '' ? 're6' : gameInput
  const target = norm(rawInput)
  for (const profile of profiles) {
    const names = [
      profile.id,
      profile.name,
      profile.zhName,
      ...(Array.isArray(profile.aliases) ? profile.aliases : []),
    ]
      .filter((value) => value != null && String(value).trim() !== '')
      .map((value) => norm(value))
    if (names.includes(target)) return profile
  }
  const available = profiles
    .map((profile) => {
      const labels = uniqueStrings([profile.id, profile.zhName, profile.name]).join(' / ')
      const aliasList = Array.isArray(profile.aliases) && profile.aliases.length > 0
        ? `；别名：${profile.aliases.join(', ')}`
        : ''
      return `${labels}${aliasList}`
    })
    .join(' | ')
  throw new Error(`未知的游戏配置："${rawInput}"。可用游戏配置：${available}`)
}

/**
 * Guess the game from archive / folder entry paths.
 * @param {Array<string|object>} entries
 * @returns {'re4r'|'re6'|null}
 */
export function detectGameFromEntries(entries) {
  if (!Array.isArray(entries)) return null
  let hasRe4r = false
  let hasRe6 = false
  for (const entry of entries) {
    const rawPath = entryName(entry)
    if (!rawPath) continue
    const normalized = norm(rawPath).replace(/\\/g, '/')

    if (
      normalized.includes('natives/stm/') ||
      normalized.includes('.mesh.') ||
      normalized.includes('.mdf2.') ||
      normalized.includes('reframework/')
    ) {
      hasRe4r = true
    }

    if (normalized.includes('nativepc/')) hasRe6 = true
    const base = normalized.slice(normalized.lastIndexOf('/') + 1)
    if (base.endsWith('.arc') && /upl(?:voice)?\d{2}/.test(base)) hasRe6 = true
  }
  if (hasRe4r) return 're4r'
  if (hasRe6) return 're6'
  return null
}

/**
 * Pick a game directory: explicit > env var > first existing default > first default.
 * @param {object} profile
 * @param {string} [explicitGameDir]
 * @param {string|string[]} [envNames]
 * @returns {string|null}
 */
export function resolveGameDir(profile, explicitGameDir, envNames = []) {
  if (typeof explicitGameDir === 'string' && explicitGameDir.trim() !== '') {
    return explicitGameDir.trim()
  }
  const names = Array.isArray(envNames) ? envNames : (typeof envNames === 'string' && envNames ? [envNames] : [])
  for (const name of names) {
    if (typeof name !== 'string' || !name) continue
    const value = process.env[name]
    if (typeof value === 'string' && value.trim() !== '') return value.trim()
  }
  const defaults = Array.isArray(profile?.defaultGameDirs)
    ? profile.defaultGameDirs.filter((dir) => typeof dir === 'string' && dir.trim() !== '')
    : []
  for (const dir of defaults) {
    try {
      if (fs.existsSync(dir)) return dir
    } catch {
      // ignore invalid/unreadable path
    }
  }
  return defaults[0] ?? null
}
