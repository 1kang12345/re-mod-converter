/**
 * Dependency-free WAV header reader and audio filename catalog classifier.
 *
 * File inspection reads at most the first 64 KiB so large voice/music assets
 * are never loaded into memory just to report format and duration.
 */
import fs from 'node:fs'
import path from 'node:path'

const WAV_HEADER_BYTES = 64 * 1024

const WAV_FORMAT_NAMES = {
  0x0001: 'PCM',
  0x0002: 'MS-ADPCM',
  0x0003: 'IEEE Float',
  0x0006: 'A-law',
  0x0007: 'μ-law',
  0x0011: 'IMA-ADPCM',
  0x0016: 'ITU G.723 ADPCM',
  0x0031: 'GSM 6.10',
  0x0040: 'ITU G.721 ADPCM',
  0x0050: 'MPEG',
  0x0055: 'MPEG Layer-3',
  0x0092: 'Dolby AC-3',
  0x0161: 'WMAudio2',
  0x0162: 'WMAudio3',
  0xfffe: 'WAVE_FORMAT_EXTENSIBLE',
}

export const AUDIO_CATEGORIES = [
  'sprint',
  'hurt_light',
  'hurt_heavy',
  'dying',
  'death',
  'attack',
  'interact',
  'dialogue',
  'other',
]

const AUDIO_CLASSIFIERS = [
  ['dying', /(?:dying|ダイイング|near[\s_.-]*death|death[\s_.-]*bed|last[\s_.-]*breath|critical[\s_.-]*(?:health|condition)|low[\s_.-]*health|瀕死|濒死|垂死|死亡寸前|虫の息)/i],
  ['death', /(?:^|[^a-z])(?:death|dead|die|deceased)(?:[^a-z]|$)|死亡|阵亡|陣亡|絶命|デス|デッド|死/i],
  ['hurt_heavy', /(?:(?:hurt|pain|damage|hit|injur(?:y|ed)|受伤|受傷|傷害|伤害|ダメージ)[^a-z]*(?:heavy|hard|major|strong|big|high|重|強|强|大)|(?:heavy|hard|major|strong|big|high|重|強|强|大)[^a-z]*(?:hurt|pain|damage|hit|injur(?:y|ed)|受伤|受傷|傷害|伤害|ダメージ)|重伤|重傷|大ダメージ|激痛)/i],
  ['hurt_light', /(?:(?:hurt|pain|damage|hit|injur(?:y|ed)|受伤|受傷|傷害|伤害|ダメージ)[^a-z]*(?:light|small|minor|soft|weak|low|弱|軽|轻|小)|(?:light|small|minor|soft|weak|low|弱|軽|轻|小)[^a-z]*(?:hurt|pain|damage|hit|injur(?:y|ed)|受伤|受傷|傷害|伤害|ダメージ)|轻伤|輕傷|軽傷|小傷|かすり傷|軽い痛)/i],
  ['hurt_light', /(?:^|[^a-z])(?:hurt|pain|ouch|injured?|damage|wound)(?:[^a-z]|$)|受伤|受傷|痛み|痛い|ダメージ|被弾|やられ/i],
  ['sprint', /(?:^|[^a-z])(?:sprint(?:ing)?|dash(?:ing)?|run(?:ning)?|jog(?:ging)?|stamina|gasp(?:ing)?|pant(?:ing)?|exhaust(?:ed|ion)?)(?:[^a-z]|$)|奔跑|冲刺|衝刺|疾走|走り|ダッシュ|スプリント|ランニング|息切れ|息遣い|喘/i],
  ['attack', /(?:^|[^a-z])(?:attack(?:ing)?|atk|swing(?:ing)?|slash(?:ing)?|punch(?:ing)?|kick(?:ing)?|strike|shoot(?:ing)?|gunshot|gun|shot|fire|firing|sword|blade|hit(?:ting)?|combat|melee)(?:[^a-z]|$)|攻击|攻擊|攻撃|斩击|斬撃|挥砍|揮砍|斩|斬|パンチ|キック|射撃|銃声|銃|殴打|斬る|殴る|アタック/i],
  ['interact', /(?:^|[^a-z])(?:interact(?:ion)?|use|door|open|close|pickup|pick[\s_.-]*up|lever|button|switch|item|equip|reload|heal|herb|spray|inventory|chest|unlock|panel|terminal)(?:[^a-z]|$)|交互|操作|开门|開門|关门|關門|拾取|拾う|ドア|スイッチ|ボタン|回復|調べる|アイテム|装填|リロード|インタラクト|開ける|閉める/i],
  ['dialogue', /(?:^|[^a-z])(?:dialog(?:ue)?|voice|vo|talk(?:ing)?|speech|line|conversation|conv|bark|grunt|scream|shout|yell|npc|serif(?:u)?|say|chat)(?:[^a-z]|$)|台詞|台词|對白|对白|對話|对话|语音|語音|ボイス|セリフ|しゃべ|会話|叫び|叫喊|ダイアログ|対話/i],
]

function toBuffer(input) {
  if (Buffer.isBuffer(input)) return input
  if (input instanceof Uint8Array) return Buffer.from(input.buffer, input.byteOffset, input.byteLength)
  if (input instanceof ArrayBuffer) return Buffer.from(input)
  return null
}

function invalidHeader(error) {
  return { valid: false, error }
}

function formatNameOf(code) {
  if (Object.prototype.hasOwnProperty.call(WAV_FORMAT_NAMES, code)) return WAV_FORMAT_NAMES[code]
  return `Unknown (0x${code.toString(16).padStart(4, '0')})`
}

/**
 * Parse a RIFF/WAVE header from the beginning of a buffer. Never throws.
 * @param {Buffer|Uint8Array|ArrayBuffer} buffer
 */
export function parseWavHeader(buffer) {
  try {
    const view = toBuffer(buffer)
    if (!view) return invalidHeader('不是有效的 WAV 数据（需要 Buffer 或 Uint8Array）')
    if (view.length < 12) return invalidHeader('WAV 文件过短（缺少 RIFF/WAVE 头）')
    if (view.toString('latin1', 0, 4) !== 'RIFF' || view.toString('latin1', 8, 12) !== 'WAVE') {
      return invalidHeader('缺少有效的 RIFF/WAVE 文件头')
    }

    let offset = 12
    let format = null
    let dataBytes = null

    while (offset + 8 <= view.length) {
      const chunkId = view.toString('latin1', offset, offset + 4)
      const chunkSize = view.readUInt32LE(offset + 4)
      const bodyOffset = offset + 8

      if (chunkId === 'fmt ') {
        if (chunkSize < 16) return invalidHeader('WAV fmt 块长度不足')
        if (bodyOffset + 16 > view.length) return invalidHeader('WAV fmt 块被截断')
        format = {
          formatCode: view.readUInt16LE(bodyOffset),
          channels: view.readUInt16LE(bodyOffset + 2),
          sampleRate: view.readUInt32LE(bodyOffset + 4),
          byteRate: view.readUInt32LE(bodyOffset + 8),
          blockAlign: view.readUInt16LE(bodyOffset + 12),
          bitsPerSample: view.readUInt16LE(bodyOffset + 14),
        }
      } else if (chunkId === 'data' && dataBytes === null) {
        dataBytes = chunkSize
      }

      if (format && dataBytes !== null) break

      const nextOffset = bodyOffset + chunkSize + (chunkSize & 1)
      if (!Number.isSafeInteger(nextOffset) || nextOffset <= offset || nextOffset > view.length) break
      offset = nextOffset
    }

    if (!format) return invalidHeader('未找到 WAV fmt 块')
    if (dataBytes === null) return invalidHeader('未找到 WAV data 块')
    if (format.channels === 0) return invalidHeader('WAV 声道数为 0')
    if (format.sampleRate === 0) return invalidHeader('WAV 采样率为 0')

    const effectiveByteRate = format.byteRate > 0
      ? format.byteRate
      : format.sampleRate * format.blockAlign
    const durationSec = effectiveByteRate > 0 && Number.isFinite(effectiveByteRate)
      ? dataBytes / effectiveByteRate
      : 0

    return {
      valid: true,
      formatCode: format.formatCode,
      formatName: formatNameOf(format.formatCode),
      channels: format.channels,
      sampleRate: format.sampleRate,
      byteRate: format.byteRate,
      blockAlign: format.blockAlign,
      bitsPerSample: format.bitsPerSample,
      dataBytes,
      durationSec,
    }
  } catch (error) {
    return invalidHeader(`WAV 头解析失败：${error?.message || String(error)}`)
  }
}

/**
 * Read only the first 64 KiB of a WAV file and parse its header.
 * @param {string} filePath
 */
export function parseWavFile(filePath) {
  const fd = fs.openSync(filePath, 'r')
  try {
    const buffer = Buffer.allocUnsafe(WAV_HEADER_BYTES)
    const bytesRead = fs.readSync(fd, buffer, 0, buffer.length, 0)
    return parseWavHeader(buffer.subarray(0, bytesRead))
  } finally {
    fs.closeSync(fd)
  }
}

/**
 * Classify an audio filename into a gameplay/voice category.
 * @param {string} filename
 */
export function classifyAudioName(filename) {
  const basename = path.basename(String(filename || ''))
  for (const [category, pattern] of AUDIO_CLASSIFIERS) {
    if (pattern.test(basename)) return category
  }
  return 'other'
}

function headerLooksValid(header) {
  if (!header || typeof header !== 'object') return false
  if (header.valid === false) return false
  if (header.valid === true) return true
  return Number(header.sampleRate) > 0 && Number(header.channels) > 0
}

function readHeaderForItem(readHeader, item) {
  const target = item.path ?? item.name ?? ''
  if (!readHeader) {
    if (!target) return invalidHeader('缺少音频文件路径')
    return parseWavFile(target)
  }

  const isHeaderShape = (value) => value && typeof value === 'object' && typeof value.valid === 'boolean'
  let first
  let firstError = null
  try {
    first = readHeader(target, item)
  } catch (error) {
    firstError = error
  }

  if (isHeaderShape(first) && first.valid) return first

  // Be liberal: some callers inject `(item) => header` while others inject
  // `(filePath) => header`. Retry with the item object if the path call failed
  // or did not produce a usable header.
  let second
  let secondError = null
  try {
    second = readHeader(item, target)
  } catch (error) {
    secondError = error
  }
  if (isHeaderShape(second) && (second.valid || !isHeaderShape(first))) return second
  if (isHeaderShape(first)) return first
  if (first !== undefined) return first
  if (second !== undefined) return second
  if (firstError) throw firstError
  if (secondError) throw secondError
  return undefined
}

function increment(map, key) {
  map[key] = (map[key] || 0) + 1
}

function round6(value) {
  return Math.round(value * 1e6) / 1e6
}

/**
 * Summarize an audio file catalog.
 * @param {Array<{name?:string, path?:string, size?:number}>} items
 * @param {{readHeader?: Function}} [options]
 */
export function inspectAudioCatalog(items, { readHeader } = {}) {
  const list = Array.isArray(items) ? items : []
  const byExtension = {}
  const categories = {}
  const sampleRates = {}
  const channels = {}
  let wavInspected = 0
  let invalidWavs = 0
  let totalDurationSec = 0
  let minDurationSec = Infinity
  let maxDurationSec = 0

  for (const rawItem of list) {
    const item = rawItem && typeof rawItem === 'object' ? rawItem : { name: String(rawItem ?? '') }
    const displayName = String(item.name || item.path || '')
    const extensionFromName = path.extname(displayName).toLowerCase().slice(1)
    const extension = extensionFromName || path.extname(String(item.path || '')).toLowerCase().slice(1) || '(none)'
    increment(byExtension, extension)

    const category = classifyAudioName(displayName)
    increment(categories, category)

    if (extension !== 'wav') continue
    wavInspected += 1
    try {
      const header = readHeaderForItem(readHeader, item)
      if (!headerLooksValid(header)) {
        invalidWavs += 1
        continue
      }
      const sampleRate = Number(header.sampleRate)
      const channelCount = Number(header.channels)
      if (Number.isFinite(sampleRate) && sampleRate > 0) increment(sampleRates, sampleRate)
      if (Number.isFinite(channelCount) && channelCount > 0) increment(channels, channelCount)
      const duration = Number(header.durationSec)
      const safeDuration = Number.isFinite(duration) && duration >= 0 ? duration : 0
      totalDurationSec += safeDuration
      if (safeDuration < minDurationSec) minDurationSec = safeDuration
      if (safeDuration > maxDurationSec) maxDurationSec = safeDuration
    } catch {
      invalidWavs += 1
    }
  }

  return {
    total: list.length,
    byExtension,
    categories,
    wavInspected,
    sampleRates,
    channels,
    totalDurationSec: round6(totalDurationSec),
    minDurationSec: round6(Number.isFinite(minDurationSec) ? minDurationSec : 0),
    maxDurationSec: round6(maxDurationSec),
    invalidWavs,
  }
}
