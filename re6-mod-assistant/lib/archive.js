/**
 * Read-only archive inspection helpers.
 *
 * ZIP files are read through the built-in central-directory parser; RAR and
 * 7z archives (and non-standard/ZIP64 ZIPs) fall back to a local 7-Zip
 * executable. Nothing is ever extracted to disk.
 */
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import { execFileSync } from 'node:child_process'

const EOCD_SIG = 0x06054b50
const CENTRAL_SIG = 0x02014b50
const LOCAL_SIG = 0x04034b50
const MAX_EOCD_SEARCH = 65_557
const SEVEN_ZIP_TIMEOUT_MS = 60_000
const SEVEN_ZIP_LIST_MAX_BUFFER = 64 * 1024 * 1024

function codedError(message, code) {
  const error = new Error(message)
  error.code = code
  return error
}

function decodeName(buffer, utf8Flag) {
  if (utf8Flag) return buffer.toString('utf8')
  for (const encoding of ['utf-8', 'gb18030']) {
    try {
      const decoded = new TextDecoder(encoding, { fatal: true }).decode(buffer)
      return decoded
    } catch {
      // try the next encoding
    }
  }
  return buffer.toString('utf8')
}

function readAt(fd, position, length) {
  const buffer = Buffer.allocUnsafe(length)
  const bytes = fs.readSync(fd, buffer, 0, length, position)
  if (bytes !== length) throw new Error(`unexpected end of ZIP at ${position}`)
  return buffer
}

function findEndOfCentralDirectory(tail) {
  for (let index = tail.length - 22; index >= 0; index -= 1) {
    if (tail.readUInt32LE(index) === EOCD_SIG) return index
  }
  return -1
}

/**
 * @param {string} filePath
 * @returns {{ entries: Array<{name:string, method:number, flags:number, crc32:number, compressedSize:number, size:number, localHeaderOffset:number, isDirectory:boolean}>, zip64: boolean }}
 */
export function listZipEntries(filePath) {
  const fd = fs.openSync(filePath, 'r')
  try {
    const stat = fs.fstatSync(fd)
    const tailLength = Math.min(MAX_EOCD_SEARCH, stat.size)
    if (tailLength < 22) throw new Error('ZIP end-of-central-directory record not found')
    const tail = readAt(fd, stat.size - tailLength, tailLength)
    const eocdInTail = findEndOfCentralDirectory(tail)
    if (eocdInTail < 0) throw new Error('ZIP end-of-central-directory record not found')
    const eocdOffset = stat.size - tailLength + eocdInTail
    const eocd = Buffer.alloc(22)
    const bytesRead = fs.readSync(fd, eocd, 0, 22, eocdOffset)
    if (bytesRead !== 22) throw new Error('incomplete ZIP end-of-central-directory')
    const thisDisk = eocd.readUInt16LE(4)
    const directoryDisk = eocd.readUInt16LE(6)
    const entriesOnDisk = eocd.readUInt16LE(8)
    const totalEntries = eocd.readUInt16LE(10)
    const directorySize = eocd.readUInt32LE(12)
    const directoryOffset = eocd.readUInt32LE(16)
    const zip64 = thisDisk === 0xffff || directoryDisk === 0xffff || entriesOnDisk === 0xffff
      || totalEntries === 0xffff || directorySize === 0xffffffff || directoryOffset === 0xffffffff
    if (zip64) throw codedError('ZIP64 archives are not supported by the built-in reader', 'ZIP64_UNSUPPORTED')
    if (thisDisk !== 0 || directoryDisk !== 0) throw new Error('multi-disk ZIP is not supported')
    if (directoryOffset + directorySize > stat.size) throw new Error('ZIP central directory is outside the file')

    const directory = Buffer.allocUnsafe(directorySize)
    const dirRead = fs.readSync(fd, directory, 0, directorySize, directoryOffset)
    if (dirRead !== directorySize) throw new Error('incomplete ZIP central directory')
    const entries = []
    let cursor = 0
    while (cursor + 46 <= directory.length && entries.length < totalEntries) {
      const signature = directory.readUInt32LE(cursor)
      if (signature !== CENTRAL_SIG) throw new Error(`invalid ZIP central directory signature at ${cursor}`)
      const flags = directory.readUInt16LE(cursor + 8)
      const method = directory.readUInt16LE(cursor + 10)
      const crc32 = directory.readUInt32LE(cursor + 16)
      const compressedSize = directory.readUInt32LE(cursor + 20)
      const size = directory.readUInt32LE(cursor + 24)
      const nameLength = directory.readUInt16LE(cursor + 28)
      const extraLength = directory.readUInt16LE(cursor + 30)
      const commentLength = directory.readUInt16LE(cursor + 32)
      const localHeaderOffset = directory.readUInt32LE(cursor + 42)
      if (compressedSize === 0xffffffff || size === 0xffffffff || localHeaderOffset === 0xffffffff) {
        throw codedError('ZIP64 entry metadata is not supported by the built-in reader', 'ZIP64_UNSUPPORTED')
      }
      if (cursor + 46 + nameLength + extraLength + commentLength > directory.length) {
        throw new Error('truncated ZIP central directory entry')
      }
      const nameBytes = directory.subarray(cursor + 46, cursor + 46 + nameLength)
      const name = decodeName(nameBytes, (flags & 0x0800) !== 0).replaceAll('\\', '/')
      entries.push({
        name,
        method,
        flags,
        crc32,
        compressedSize,
        size,
        localHeaderOffset,
        isDirectory: name.endsWith('/'),
      })
      cursor += 46 + nameLength + extraLength + commentLength
    }
    if (entries.length !== totalEntries) throw new Error(`ZIP declares ${totalEntries} entries but ${entries.length} were read`)
    return { entries, zip64: false }
  } finally {
    fs.closeSync(fd)
  }
}

/**
 * Read one entry from a ZIP without extracting the archive.
 * @param {string} filePath
 * @param {{name:string, method:number, compressedSize:number, size:number, localHeaderOffset:number}} entry
 * @param {number} maxBytes
 * @returns {Buffer}
 */
export function readZipEntry(filePath, entry, maxBytes = 160 * 1024 * 1024) {
  if (!entry || typeof entry !== 'object') throw new Error('ZIP entry 无效')
  if (entry.size > maxBytes) throw new Error(`ZIP entry is too large to inspect: ${entry.size} bytes`)
  const fd = fs.openSync(filePath, 'r')
  try {
    const local = Buffer.alloc(30)
    const bytesRead = fs.readSync(fd, local, 0, 30, entry.localHeaderOffset)
    if (bytesRead !== 30 || local.readUInt32LE(0) !== LOCAL_SIG) throw new Error('invalid ZIP local header')
    const nameLength = local.readUInt16LE(26)
    const extraLength = local.readUInt16LE(28)
    const dataOffset = entry.localHeaderOffset + 30 + nameLength + extraLength
    const compressed = readAt(fd, dataOffset, entry.compressedSize)
    if (entry.method === 0) {
      if (compressed.length > maxBytes) throw new Error(`ZIP entry is too large to inspect: ${compressed.length} bytes`)
      return compressed
    }
    if (entry.method === 8) return zlib.inflateRawSync(compressed, { maxOutputLength: maxBytes })
    throw new Error(`unsupported ZIP compression method ${entry.method}`)
  } finally {
    fs.closeSync(fd)
  }
}

export function basenameOfZipPath(name) {
  const index = name.lastIndexOf('/')
  return index >= 0 ? name.slice(index + 1) : name
}

function isExistingFile(candidate) {
  if (!candidate) return false
  try {
    const resolved = path.resolve(candidate)
    return fs.statSync(resolved).isFile()
  } catch {
    return false
  }
}

let cachedPathKey = null
let cachedPathValue = null

function findSevenZipOnPath() {
  const pathEnv = process.env.PATH || ''
  const cacheKey = `${process.platform}\0${pathEnv}`
  if (cacheKey === cachedPathKey) return cachedPathValue
  const names = process.platform === 'win32' ? ['7z.exe', '7z'] : ['7z', '7za']
  let found = null
  for (const directory of pathEnv.split(path.delimiter)) {
    if (!directory) continue
    for (const name of names) {
      const candidate = path.join(directory.replace(/^"|"$/g, ''), name)
      if (isExistingFile(candidate)) {
        found = path.resolve(candidate)
        break
      }
    }
    if (found) break
  }
  cachedPathKey = cacheKey
  cachedPathValue = found
  return found
}

/**
 * Locate a 7-Zip executable without invoking a shell.
 * @param {string} [explicitPath]
 * @returns {string|null}
 */
export function findSevenZip(explicitPath) {
  const candidates = []
  if (explicitPath) candidates.push(explicitPath)
  for (const envName of ['MOD_ASSISTANT_7Z_PATH', 'RE6_MOD_7Z_PATH', 'SEVEN_ZIP_PATH']) {
    const value = process.env[envName]
    if (value) candidates.push(value)
  }
  candidates.push(
    'D:\\tools\\7zip\\7z.exe',
    'C:\\Program Files\\7-Zip\\7z.exe',
    'C:\\Program Files (x86)\\7-Zip\\7z.exe',
  )
  for (const candidate of candidates) {
    if (isExistingFile(candidate)) return path.resolve(candidate)
  }
  return findSevenZipOnPath()
}

function parseSizeValue(value) {
  if (value === undefined || value === null) return 0
  const normalized = String(value).trim().replaceAll(',', '')
  if (!normalized || !/^\d+$/.test(normalized)) return 0
  const parsed = Number(normalized)
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : 0
}

function sevenZipEntryFromBlock(block) {
  const rawName = block.Path
  if (!rawName) return null
  const normalized = rawName.replaceAll('\\', '/')
  const attributes = String(block.Attributes || '').trim()
  const folderFlag = block.Folder === '+'
  const attributeDirectory = attributes.startsWith('D')
  const trailingDirectory = rawName.endsWith('/') || rawName.endsWith('\\')
  const isDirectory = folderFlag || attributeDirectory || trailingDirectory
  let name = normalized
  if (isDirectory && !name.endsWith('/')) name += '/'

  const entry = {
    name,
    rawName,
    size: parseSizeValue(block.Size),
    compressedSize: parseSizeValue(block['Packed Size']),
    isDirectory,
  }
  if (block.Method) entry.method = block.Method
  const crc = String(block.CRC || '').trim()
  if (/^[0-9a-fA-F]{1,8}$/.test(crc)) entry.crc32 = Number.parseInt(crc, 16)
  const offset = String(block.Offset || '').trim()
  if (/^\d+$/.test(offset)) entry.localHeaderOffset = Number(offset)
  return entry
}

function parseSevenZipSltOutput(stdout) {
  const text = Buffer.isBuffer(stdout) ? stdout.toString('utf8') : String(stdout)
  const lines = text.replace(/\r\n?/g, '\n').split('\n')
  const entries = []
  let block = {}

  const flush = () => {
    if (Object.keys(block).length > 0) {
      // With -ba there is no archive summary block; guard against one anyway.
      const isArchiveSummary = block.Type !== undefined && block.Size === undefined && block['Packed Size'] === undefined
      if (!isArchiveSummary) {
        const entry = sevenZipEntryFromBlock(block)
        if (entry) entries.push(entry)
      }
    }
    block = {}
  }

  for (const line of lines) {
    if (line.trim() === '') {
      flush()
      continue
    }
    const separator = line.indexOf(' = ')
    if (separator < 0) continue
    const key = line.slice(0, separator)
    const value = line.slice(separator + 3)
    if (key === 'Path' && Object.prototype.hasOwnProperty.call(block, 'Path')) flush()
    block[key] = value
  }
  flush()
  return entries
}

function wrapSevenZipError(error) {
  const stderr = error && error.stderr ? Buffer.from(error.stderr).toString('utf8').trim() : ''
  const wrapped = new Error(`7-Zip 执行失败：${stderr || error?.message || '未知错误'}`)
  wrapped.code = error?.code === 'ENOENT' ? 'SEVEN_ZIP_MISSING' : 'SEVEN_ZIP_FAILED'
  if (error) wrapped.cause = error
  return wrapped
}

function runSevenZip(exe, args, options) {
  try {
    return execFileSync(exe, args, options)
  } catch (error) {
    throw wrapSevenZipError(error)
  }
}

function listWithSevenZip(filePath, exe) {
  const stdout = runSevenZip(exe, ['l', '-slt', '-sccUTF-8', '-ba', filePath], {
    encoding: 'utf8',
    maxBuffer: SEVEN_ZIP_LIST_MAX_BUFFER,
    timeout: SEVEN_ZIP_TIMEOUT_MS,
  })
  return parseSevenZipSltOutput(stdout)
}

/**
 * List entries in a .zip, .rar or .7z archive (read-only).
 * @param {string} filePath
 * @param {{sevenZipPath?: string}} [options]
 */
export function listArchiveEntries(filePath, { sevenZipPath } = {}) {
  const extension = path.extname(filePath).toLowerCase()
  if (extension === '.zip') {
    try {
      const { entries, zip64 } = listZipEntries(filePath)
      return { format: 'zip', backend: 'builtin', entries, zip64, sevenZipPath: null }
    } catch (error) {
      const exe = findSevenZip(sevenZipPath)
      if (!exe) throw error
      const entries = listWithSevenZip(filePath, exe)
      return {
        format: 'zip',
        backend: '7z',
        entries,
        zip64: error?.code === 'ZIP64_UNSUPPORTED',
        sevenZipPath: exe,
      }
    }
  }
  if (extension === '.rar' || extension === '.7z') {
    const exe = findSevenZip(sevenZipPath)
    if (!exe) {
      throw codedError(
        '检查 .rar/.7z 压缩包需要 7-Zip；未找到 7z 可执行文件，请安装 7-Zip 或设置 MOD_ASSISTANT_7Z_PATH。',
        'SEVEN_ZIP_MISSING',
      )
    }
    const format = extension.slice(1)
    const entries = listWithSevenZip(filePath, exe)
    return { format, backend: '7z', entries, zip64: false, sevenZipPath: exe }
  }
  throw codedError(`不支持的压缩包格式：${extension || '(无扩展名)'}`, 'UNSUPPORTED_ARCHIVE')
}

/**
 * Read a single archive entry into memory, enforcing maxBytes.
 * @param {string} filePath
 * @param {string|{name?:string, rawName?:string, method?:number, size?:number, localHeaderOffset?:number}} entryOrName
 * @param {{maxBytes?:number, sevenZipPath?:string}} [options]
 * @returns {Buffer}
 */
export function readArchiveEntry(filePath, entryOrName, { maxBytes = 180 * 1024 * 1024, sevenZipPath } = {}) {
  const extension = path.extname(filePath).toLowerCase()
  if (
    extension === '.zip'
    && entryOrName
    && typeof entryOrName === 'object'
    && typeof entryOrName.localHeaderOffset === 'number'
    && (entryOrName.method === 0 || entryOrName.method === 8)
  ) {
    return readZipEntry(filePath, entryOrName, maxBytes)
  }

  if (entryOrName && typeof entryOrName === 'object' && Number(entryOrName.size) > maxBytes) {
    throw new Error(`Archive entry is too large to inspect: ${entryOrName.size} bytes`)
  }

  const exe = findSevenZip(sevenZipPath)
  if (!exe) {
    throw codedError(
      '读取该压缩包条目需要 7-Zip；未找到 7z 可执行文件，请安装 7-Zip 或设置 MOD_ASSISTANT_7Z_PATH。',
      'SEVEN_ZIP_MISSING',
    )
  }

  const baseNames = []
  if (typeof entryOrName === 'string') baseNames.push(entryOrName)
  else if (entryOrName && typeof entryOrName === 'object') {
    if (typeof entryOrName.rawName === 'string') baseNames.push(entryOrName.rawName)
    if (typeof entryOrName.name === 'string') baseNames.push(entryOrName.name)
  }
  if (baseNames.length === 0) throw new Error('Archive entry 名称无效')

  const candidates = []
  const addCandidate = (value) => {
    if (value && !candidates.includes(value)) candidates.push(value)
  }
  for (const base of baseNames) {
    addCandidate(base)
    if (base.includes('/')) addCandidate(base.replaceAll('/', '\\'))
    if (base.includes('\\')) addCandidate(base.replaceAll('\\', '/'))
  }

  const maxBuffer = maxBytes + 1024 * 1024
  let lastError = null
  for (const entryPath of candidates) {
    try {
      const output = runSevenZip(exe, ['x', '-so', '-y', '-sccUTF-8', filePath, entryPath], {
        maxBuffer,
        timeout: SEVEN_ZIP_TIMEOUT_MS,
      })
      const buffer = Buffer.isBuffer(output) ? output : Buffer.from(output)
      if (buffer.length > maxBytes) throw new Error(`Archive entry is too large to inspect: ${buffer.length} bytes`)
      return buffer
    } catch (error) {
      lastError = error
    }
  }
  throw lastError || new Error(`无法从压缩包读取条目：${baseNames[0]}`)
}
