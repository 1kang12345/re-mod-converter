/**
 * Local master package registry (`<dataDir>/masters.json`).
 *
 * Replaces hardcoded personal master paths/names with a user-managed registry
 * that works across any game profile, while still falling back gracefully to
 * scanned local example packages when no explicit master is registered.
 */
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'

export const REGISTRY_VERSION = 1
export const REGISTRY_FILENAME = 'masters.json'

function emptyRegistry() {
  return {
    version: REGISTRY_VERSION,
    updatedAt: null,
    masters: [],
  }
}

export function registryPathFor(dataDir) {
  return path.join(path.resolve(dataDir), REGISTRY_FILENAME)
}

export function loadRegistry(dataDir) {
  const filePath = registryPathFor(dataDir)
  try {
    const raw = JSON.parse(fs.readFileSync(filePath, 'utf8'))
    if (raw && typeof raw === 'object' && Array.isArray(raw.masters)) {
      return {
        version: raw.version ?? REGISTRY_VERSION,
        updatedAt: raw.updatedAt ?? null,
        masters: raw.masters.filter((item) => item && typeof item === 'object' && typeof item.path === 'string'),
      }
    }
  } catch {
    // Missing or unreadable registry -> start clean
  }
  return emptyRegistry()
}

export function saveRegistry(dataDir, registry) {
  const filePath = registryPathFor(dataDir)
  fs.mkdirSync(path.dirname(filePath), { recursive: true })
  const payload = {
    version: REGISTRY_VERSION,
    updatedAt: new Date().toISOString(),
    masters: registry.masters,
  }
  const tmp = `${filePath}.${process.pid}.tmp`
  fs.writeFileSync(tmp, `${JSON.stringify(payload, null, 2)}\n`, 'utf8')
  fs.renameSync(tmp, filePath)
  return filePath
}

export function computeFileSha256(filePath) {
  const hash = crypto.createHash('sha256')
  const fd = fs.openSync(filePath, 'r')
  try {
    const chunk = Buffer.allocUnsafe(1024 * 1024)
    let bytesRead
    while ((bytesRead = fs.readSync(fd, chunk, 0, chunk.length, null)) > 0) {
      hash.update(bytesRead === chunk.length ? chunk : chunk.subarray(0, bytesRead))
    }
    return hash.digest('hex')
  } finally {
    fs.closeSync(fd)
  }
}

export function listRegisteredMasters(dataDir, { game, target, kind } = {}) {
  const registry = loadRegistry(dataDir)
  return registry.masters
    .filter((entry) => {
      if (game && entry.game !== game) return false
      if (target && entry.target !== target) return false
      if (kind && entry.kind !== kind) return false
      return true
    })
    .map((entry) => ({
      ...entry,
      exists: Boolean(entry.path && fs.existsSync(entry.path)),
    }))
}

/**
 * Register or update a master package in `<dataDir>/masters.json`.
 */
export function registerMasterEntry(dataDir, entryInput) {
  const resolvedPath = path.resolve(entryInput.path)
  if (!fs.existsSync(resolvedPath)) {
    throw new Error(`母版路径不存在：${resolvedPath}`)
  }
  const stat = fs.statSync(resolvedPath)
  const isFile = stat.isFile()
  const registry = loadRegistry(dataDir)

  const id = entryInput.id || `${entryInput.game}:${entryInput.target}:${entryInput.kind || 'model'}:${path.basename(resolvedPath)}`
  const sha256 = isFile ? (entryInput.sha256 || computeFileSha256(resolvedPath)) : null
  const setDefault = entryInput.isDefault !== false

  const record = {
    id,
    game: entryInput.game,
    target: entryInput.target,
    kind: entryInput.kind || 'model',
    pipeline: entryInput.pipeline || null,
    name: entryInput.name || path.basename(resolvedPath).replace(/\.(zip|rar|7z)$/iu, ''),
    version: entryInput.version || '',
    path: resolvedPath,
    container: isFile ? path.extname(resolvedPath).toLowerCase().replace(/^\./u, '') || 'file' : 'directory',
    size: isFile ? stat.size : null,
    sha256,
    isDefault: setDefault,
    verified: Boolean(entryInput.verified),
    notes: entryInput.notes || '',
    stats: entryInput.stats || null,
    registeredAt: new Date().toISOString(),
  }

  // If this becomes the default for (game, target, kind), demote prior defaults.
  if (setDefault) {
    for (const item of registry.masters) {
      if (item.game === record.game && item.target === record.target && item.kind === record.kind) {
        item.isDefault = false
      }
    }
  }

  const existingIndex = registry.masters.findIndex(
    (item) => item.id === record.id || (item.game === record.game && item.target === record.target && item.kind === record.kind && path.resolve(item.path).toLowerCase() === resolvedPath.toLowerCase()),
  )
  if (existingIndex >= 0) {
    registry.masters[existingIndex] = record
  } else {
    registry.masters.push(record)
  }

  const registryPath = saveRegistry(dataDir, registry)
  return { record: { ...record, exists: true }, registryPath }
}

export function removeMasterEntry(dataDir, idOrPath) {
  const registry = loadRegistry(dataDir)
  const targetNorm = String(idOrPath ?? '').trim().toLowerCase()
  const before = registry.masters.length
  registry.masters = registry.masters.filter((item) => {
    if (item.id.toLowerCase() === targetNorm) return false
    if (path.resolve(item.path).toLowerCase() === targetNorm) return false
    return true
  })
  const removed = before - registry.masters.length
  if (removed > 0) saveRegistry(dataDir, registry)
  return { removed }
}

/**
 * Resolve the best available master for (game, target, kind):
 *   1. Explicit `--master` path supplied by caller
 *   2. Registered default (or first existing) entry in `<dataDir>/masters.json`
 *   3. Best matching local scanned package from `index` (accepted + complete > complete > any)
 */
export function resolveMaster({
  dataDir,
  game,
  target,
  kind = 'model',
  explicitMasterPath = null,
  index = null,
}) {
  if (explicitMasterPath && String(explicitMasterPath).trim() !== '') {
    const resolved = path.resolve(String(explicitMasterPath).trim())
    const exists = fs.existsSync(resolved)
    return {
      source: 'explicit',
      masterPath: exists ? resolved : null,
      requestedPath: resolved,
      exists,
      record: {
        name: path.basename(resolved).replace(/\.(zip|rar|7z)$/iu, ''),
        path: resolved,
        source: 'explicit',
        verified: false,
      },
      candidates: [],
      warning: exists ? '' : `显式指定的母版路径不存在：${resolved}`,
    }
  }

  const registered = listRegisteredMasters(dataDir, { game, target, kind })
  const existingRegistered = registered.filter((item) => item.exists)
  const defaultReg = existingRegistered.find((item) => item.isDefault) || existingRegistered[0]
  if (defaultReg) {
    return {
      source: 'registry',
      masterPath: defaultReg.path,
      requestedPath: defaultReg.path,
      exists: true,
      record: defaultReg,
      candidates: existingRegistered,
      warning: '',
    }
  }

  if (index && kind === 'model') {
    const pool = (index.modelRecords || [])
      .filter((rec) => (!rec.game || rec.game === game) && rec.target === target && !rec.error && rec.path && fs.existsSync(rec.path))
    if (pool.length > 0) {
      const scored = [...pool].sort((a, b) => {
        const score = (rec) => (rec.accepted ? 100 : 0) + (rec.complete ? 40 : 0) + (rec.hasModinfo ? 10 : 0) - (rec.external ? 25 : 0) - (rec.candidate ? 5 : 0)
        return score(b) - score(a) || a.name.localeCompare(b.name)
      })
      const best = scored[0]
      return {
        source: 'scanned',
        masterPath: best.path,
        requestedPath: best.path,
        exists: true,
        record: best,
        candidates: scored.slice(0, 6),
        warning: best.accepted ? '' : '当前自动选中的母版来自本地扫描库（尚未登记到 masters.json 或标记为已验收），请在合同中确认。',
      }
    }
  }

  const missingReg = registered.find((item) => !item.exists)
  return {
    source: 'none',
    masterPath: null,
    requestedPath: missingReg?.path ?? null,
    exists: false,
    record: null,
    candidates: [],
    warning: missingReg
      ? `已登记的母版路径已失效：${missingReg.path}；请重新登记或使用 --master 指定本地母版。`
      : '',
  }
}
