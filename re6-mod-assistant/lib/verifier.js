/**
 * Offline package verifier for multiple game profiles (RE6, RE4R, custom).
 *
 * Inspects a candidate package (.zip / .rar / .7z / folder) read-only without
 * extracting to disk or touching game files, validates structure/slots/modinfo,
 * optionally compares against a master package (diff), and for RE4R can audit
 * file-path collisions against a live Fluffy Mod Manager `installed.ini`.
 */
import fs from 'node:fs'
import path from 'node:path'
import { listArchiveEntries, readArchiveEntry, basenameOfZipPath } from './archive.js'
import { decodeTextBuffer, parseModinfoText, walkFiles } from './scanner.js'
import { getProfile, detectGameFromEntries } from './profiles/index.js'

const ARCHIVE_EXT = /\.(zip|rar|7z)$/iu
const NON_RUNTIME_FILE = /(?:^|\/)(?:modinfo\.ini|readme[^/]*|changelog[^/]*|license[^/]*|.*\.(?:txt|md|jpg|jpeg|png|webp|gif|bmp|url|lnk))$/iu

function readPackageSnapshot(packagePath, { sevenZipPath } = {}) {
  const resolved = path.resolve(packagePath)
  if (!fs.existsSync(resolved)) {
    throw new Error(`待校验包路径不存在：${resolved}`)
  }
  const stat = fs.statSync(resolved)
  if (stat.isDirectory()) {
    const absFiles = walkFiles(resolved, { maxDepth: 12 })
    const entries = absFiles.map((abs) => {
      const rel = path.relative(resolved, abs).replaceAll('\\', '/')
      const fstat = fs.statSync(abs)
      return { name: rel, size: fstat.size, isDirectory: false, absPath: abs }
    })
    return {
      source: resolved,
      container: 'directory',
      backend: 'fs',
      entries,
      readText(entry) {
        return decodeTextBuffer(fs.readFileSync(entry.absPath))
      },
    }
  }
  if (stat.isFile() && ARCHIVE_EXT.test(resolved)) {
    const listed = listArchiveEntries(resolved, { sevenZipPath })
    const entries = listed.entries.filter((entry) => !entry.isDirectory && !entry.name.endsWith('/'))
    return {
      source: resolved,
      container: listed.format,
      backend: listed.backend,
      entries,
      readText(entry) {
        const buf = readArchiveEntry(resolved, entry, { maxBytes: 1_000_000, sevenZipPath })
        return decodeTextBuffer(buf)
      },
    }
  }
  throw new Error(`不支持的待校验包格式：${resolved}（请提供 .zip/.rar/.7z 或解包目录）`)
}

export function parseFluffyInstalledIni(iniPath) {
  const resolved = path.resolve(iniPath)
  if (!fs.existsSync(resolved)) return null
  const text = fs.readFileSync(resolved, 'utf8').replace(/^\uFEFF/u, '')
  const sections = []
  let current = null
  for (const rawLine of text.split(/\r?\n/u)) {
    const line = rawLine.trim()
    if (!line || line.startsWith(';') || line.startsWith('#')) continue
    if (line.startsWith('[') && line.endsWith(']')) {
      current = { name: line.slice(1, -1).trim(), installType: '', files: [] }
      sections.push(current)
      continue
    }
    if (!current) continue
    const eq = line.indexOf('=')
    if (eq < 0) continue
    const key = line.slice(0, eq).trim().toLowerCase()
    const value = line.slice(eq + 1).trim().replaceAll('\\', '/')
    if (key === 'installtype') current.installType = value
    else if (key === 'file' && value) current.files.push(value)
  }
  return { path: resolved, sections }
}

function addCheck(checks, id, level, title, detail) {
  checks.push({ id, level, title, detail })
}

function collectComponents(snapshot, checks) {
  const modinfoEntries = snapshot.entries.filter((entry) => basenameOfZipPath(entry.name).toLowerCase() === 'modinfo.ini')
  const components = []
  for (const entry of modinfoEntries) {
    let parsed
    try {
      parsed = parseModinfoText(snapshot.readText(entry))
    } catch (error) {
      addCheck(checks, `modinfo-read-${entry.name}`, 'fail', `无法读取 ${entry.name}`, error instanceof Error ? error.message : String(error))
      continue
    }
    const slash = entry.name.lastIndexOf('/')
    const dir = slash >= 0 ? entry.name.slice(0, slash) : ''
    const prefix = dir ? `${dir}/` : ''
    const owned = snapshot.entries
      .filter((item) => (prefix ? item.name.startsWith(prefix) : true))
      .map((item) => (prefix ? item.name.slice(prefix.length) : item.name))
    const runtimeFiles = owned.filter((rel) => rel && !NON_RUNTIME_FILE.test(rel))
    components.push({
      dir,
      modinfoPath: entry.name,
      name: parsed.name,
      version: parsed.version,
      author: parsed.author,
      addonfor: parsed.addonfor,
      isAddon: Boolean(parsed.addonfor),
      description: parsed.description,
      runtimeFiles,
    })
  }
  return components
}

function computeMasterDiff(candidateEntries, masterPath, { sevenZipPath } = {}) {
  if (!masterPath || !fs.existsSync(masterPath)) return null
  const masterSnap = readPackageSnapshot(masterPath, { sevenZipPath })
  const normalizeList = (entries) => {
    const map = new Map()
    for (const entry of entries) {
      const base = basenameOfZipPath(entry.name).toLowerCase()
      if (!base || NON_RUNTIME_FILE.test(entry.name)) continue
      map.set(base, entry.name)
    }
    return map
  }
  const candMap = normalizeList(candidateEntries)
  const mastMap = normalizeList(masterSnap.entries)
  const missingFromCandidate = []
  const extraInCandidate = []
  const shared = []
  for (const [key, name] of mastMap.entries()) {
    if (candMap.has(key)) shared.push(name)
    else missingFromCandidate.push(name)
  }
  for (const [key, name] of candMap.entries()) {
    if (!mastMap.has(key)) extraInCandidate.push(name)
  }
  return {
    masterPath: path.resolve(masterPath),
    sharedCount: shared.length,
    missingFromCandidate: missingFromCandidate.sort(),
    extraInCandidate: extraInCandidate.sort(),
  }
}

function verifyRe6Package(snapshot, profile, target, checks, masterDiff) {
  const files = snapshot.entries
  const topDirs = [...new Set(files.map((e) => e.name.split('/')[0]))]
  const modinfoEntries = files.filter((e) => basenameOfZipPath(e.name).toLowerCase() === 'modinfo.ini')
  const arcEntries = files.filter((e) => e.name.toLowerCase().endsWith('.arc'))
  const texEntries = files.filter((e) => e.name.toLowerCase().endsWith('.tex'))
  const voiceArcEntries = arcEntries.filter((e) => /^uPlVoice\d{2}_veng\.arc$/iu.test(basenameOfZipPath(e.name)))
  const isVoicePack = voiceArcEntries.length > 0 && arcEntries.length === voiceArcEntries.length

  if (snapshot.container !== 'directory') {
    if (topDirs.length === 1) {
      addCheck(checks, 'top-dir', 'pass', '单顶层目录结构', `顶层目录：${topDirs[0]}`)
    } else {
      addCheck(checks, 'top-dir', 'warn', '非单顶层目录结构', `检测到 ${topDirs.length} 个顶层项：${topDirs.slice(0, 6).join('、')}`)
    }
  }

  const arcNamesLower = arcEntries.map((e) => basenameOfZipPath(e.name).toLowerCase())
  const uniqueArcSet = new Set(arcNamesLower)
  const duplicateArcs = arcNamesLower.length - uniqueArcSet.size
  if (duplicateArcs === 0) {
    addCheck(checks, 'dup-arc', 'pass', '无重复 ARC 条目', `唯一 ARC：${uniqueArcSet.size} 个`)
  } else {
    addCheck(checks, 'dup-arc', 'fail', '存在重复 ARC 条目', `总条目 ${arcNamesLower.length}，唯一 ${uniqueArcSet.size}，重复 ${duplicateArcs} 个`)
  }

  const texNamesLower = texEntries.map((e) => basenameOfZipPath(e.name).toLowerCase())
  const uniqueTexSet = new Set(texNamesLower)
  const duplicateTex = texNamesLower.length - uniqueTexSet.size
  if (duplicateTex === 0) {
    addCheck(checks, 'dup-tex', 'pass', '无重复 TEX 条目', `唯一 TEX：${uniqueTexSet.size} 个`)
  } else {
    addCheck(checks, 'dup-tex', 'warn', '存在重复 TEX 条目', `总条目 ${texNamesLower.length}，唯一 ${uniqueTexSet.size}，重复 ${duplicateTex} 个`)
  }

  const character = target ? profile.characters?.[target] : null
  if (isVoicePack) {
    const expectedArc = character?.voice?.arc
    if (voiceArcEntries.length === 1) {
      const actualArc = basenameOfZipPath(voiceArcEntries[0].name)
      if (!expectedArc || actualArc.toLowerCase() === expectedArc.toLowerCase()) {
        addCheck(checks, 'voice-arc', 'pass', '语音目标 ARC 匹配', `发现 ${actualArc}`)
      } else {
        addCheck(checks, 'voice-arc', 'fail', '语音目标 ARC 不匹配', `期望 ${expectedArc}，实际 ${actualArc}`)
      }
    } else {
      addCheck(checks, 'voice-arc', 'fail', '语音 ARC 数量异常', `期望 1 个，实际 ${voiceArcEntries.length} 个`)
    }
    const csvCount = files.filter((e) => e.name.toLowerCase().endsWith('.csv')).length
    const wavCount = files.filter((e) => e.name.toLowerCase().endsWith('.wav')).length
    addCheck(
      checks,
      'voice-docs',
      csvCount >= 3 ? 'pass' : 'warn',
      '语音交付说明与预览附件',
      `CSV ${csvCount} 个，预览 WAV ${wavCount} 个`,
    )
    return { mode: 'voice', arcCount: uniqueArcSet.size, texCount: uniqueTexSet.size, topDirs }
  }

  if (modinfoEntries.length >= 1) {
    const parsed = parseModinfoText(snapshot.readText(modinfoEntries[0]))
    if (parsed.name) {
      addCheck(checks, 'modinfo', 'pass', 'modinfo.ini 有效', `name="${parsed.name}"${parsed.version ? `, version=${parsed.version}` : ''}`)
    } else {
      addCheck(checks, 'modinfo', 'warn', 'modinfo.ini 缺少 name 字段', `路径：${modinfoEntries[0].name}`)
    }
  } else {
    addCheck(checks, 'modinfo', 'warn', '缺少 modinfo.ini', '包内未找到 modinfo.ini')
  }

  if (character?.pack) {
    const pack = character.pack
    if (uniqueArcSet.size === pack.arcCount) {
      addCheck(checks, 'arc-count', 'pass', 'ARC 数量与目标口径一致', `${uniqueArcSet.size} / ${pack.arcCount}`)
    } else if (uniqueArcSet.size < pack.arcCount) {
      addCheck(checks, 'arc-count', 'fail', 'ARC 数量不足（可能缺少身体/支撑/贴图包）', `实际 ${uniqueArcSet.size} 个，目标 ${character.zh} 要求 ${pack.arcCount} 个`)
    } else {
      addCheck(checks, 'arc-count', 'warn', 'ARC 数量多于标准口径', `实际 ${uniqueArcSet.size} 个，标准口径 ${pack.arcCount} 个（请确认无跨角色冗余包）`)
    }

    const missingBodies = (pack.bodies || []).filter((body) => !uniqueArcSet.has(body.toLowerCase()))
    if (missingBodies.length === 0) {
      addCheck(checks, 'body-arcs', 'pass', '必需身体 ARC 完整', (pack.bodies || []).join('、'))
    } else {
      addCheck(checks, 'body-arcs', 'fail', '缺少必需身体 ARC', `缺失：${missingBodies.join('、')}`)
    }

    const menuArc = pack.menu ? `${pack.menu.toLowerCase()}.arc` : null
    if (menuArc) {
      if (uniqueArcSet.has(menuArc)) {
        addCheck(checks, 'menu-arc', 'pass', 'Menu 展示 ARC 存在', `${pack.menu}.arc`)
      } else {
        addCheck(checks, 'menu-arc', 'warn', '缺少 Menu 展示 ARC', `未找到 ${pack.menu}.arc`)
      }
    }

    const missingExtras = (pack.extras || []).filter((extra) => !uniqueArcSet.has(extra.toLowerCase()))
    if (pack.extras?.length) {
      if (missingExtras.length === 0) {
        addCheck(checks, 'extra-arcs', 'pass', '目标章节额外 ARC 完整', pack.extras.join('、'))
      } else {
        addCheck(checks, 'extra-arcs', 'fail', '缺少目标章节额外 ARC', `缺失：${missingExtras.join('、')}`)
      }
    }

    if (uniqueTexSet.size === pack.texCount) {
      addCheck(checks, 'tex-count', 'pass', '松散 TEX 数量符合现代口径', `${uniqueTexSet.size} 张`)
    } else if (uniqueTexSet.size === 0) {
      addCheck(checks, 'tex-count', 'warn', '包内无松散 TEX 文件', `现代口径通常含 ${pack.texCount} 张自备 TEX（atlas + flat），请确认是否内置于 ARC`)
    } else {
      addCheck(checks, 'tex-count', 'warn', '松散 TEX 数量不同于现代 2-TEX 口径', `实际 ${uniqueTexSet.size} 张，常见口径 ${pack.texCount} 张（需审计材质依赖）`)
    }
  } else if (target) {
    addCheck(checks, 'target-pack', 'warn', '该目标无内置固定包口径', `目标 ${target} 缺少标准 ARC 数量口径，请结合母版 diff 审查`)
  }

  if (masterDiff) {
    if (masterDiff.missingFromCandidate.length === 0) {
      addCheck(checks, 'master-diff', 'pass', '与母版运行时文件清单对齐', `匹配 ${masterDiff.sharedCount} 项，额外 ${masterDiff.extraInCandidate.length} 项`)
    } else {
      addCheck(
        checks,
        'master-diff',
        'fail',
        '相对母版缺失运行时文件',
        `缺失 ${masterDiff.missingFromCandidate.length} 项：${masterDiff.missingFromCandidate.slice(0, 8).join('、')}${masterDiff.missingFromCandidate.length > 8 ? ' 等' : ''}`,
      )
    }
  }

  return { mode: 'model', arcCount: uniqueArcSet.size, texCount: uniqueTexSet.size, topDirs }
}

function verifyRe4rPackage(snapshot, profile, target, checks, masterDiff, { installedIniPath } = {}) {
  const files = snapshot.entries
  const components = collectComponents(snapshot, checks)
  const mainComponents = components.filter((c) => !c.isAddon)
  const addonComponents = components.filter((c) => c.isAddon)

  if (components.length === 0) {
    addCheck(checks, 'fluffy-modinfo', 'warn', '未发现 Fluffy modinfo.ini', 'Fluffy Mod Manager 需要 modinfo.ini 来识别主 MOD 与 addon')
  } else {
    const summaryText = `共 ${components.length} 个组件（主 MOD ${mainComponents.length} 个，addon ${addonComponents.length} 个）：${components.map((c) => c.name || c.dir).join('、')}`
    addCheck(checks, 'fluffy-modinfo', 'pass', 'Fluffy modinfo.ini 可解析', summaryText)
  }

  // Verify addonfor links.
  const mainNames = new Set(mainComponents.map((c) => c.name.toLowerCase()))
  for (const addon of addonComponents) {
    if (mainNames.has(addon.addonfor.toLowerCase())) {
      addCheck(checks, `addon-${addon.dir || addon.name}`, 'pass', `Addon 关联正确：${addon.name}`, `addonfor="${addon.addonfor}"（启用时须排在主 MOD 之后）`)
    } else {
      addCheck(checks, `addon-${addon.dir || addon.name}`, 'warn', `Addon 指向包外主 MOD：${addon.name}`, `addonfor="${addon.addonfor}" 不在本压缩包内，请确认对应主 MOD 已安装`)
    }
  }

  // Inspect runtime paths (natives/STM/... and reframework/...).
  const allRuntimePaths = []
  if (components.length > 0) {
    for (const c of components) allRuntimePaths.push(...c.runtimeFiles)
  } else {
    for (const e of files) {
      if (!NON_RUNTIME_FILE.test(e.name)) allRuntimePaths.push(e.name)
    }
  }

  const lowerRuntime = allRuntimePaths.map((p) => p.toLowerCase())
  const meshFiles = lowerRuntime.filter((p) => /\.mesh(?:\.\d+)?$/u.test(p))
  const mdfFiles = lowerRuntime.filter((p) => /\.mdf2(?:\.\d+)?$/u.test(p))
  const texFiles = lowerRuntime.filter((p) => /\.tex(?:\.\d+)?$/u.test(p))
  const chainFiles = lowerRuntime.filter((p) => /\.chain(?:\.\d+)?$/u.test(p))
  const luaFiles = lowerRuntime.filter((p) => p.endsWith('.lua'))

  if (lowerRuntime.some((p) => p.startsWith('natives/stm/') || p.startsWith('reframework/'))) {
    addCheck(
      checks,
      're4r-layout',
      'pass',
      'RE4R 运行时目录规范',
      `mesh=${meshFiles.length}, mdf2=${mdfFiles.length}, tex=${texFiles.length}, chain=${chainFiles.length}, lua=${luaFiles.length}`,
    )
  } else {
    addCheck(checks, 're4r-layout', 'fail', '未检测到 natives/STM/ 或 reframework/ 运行时路径', '请确认目录层级未多包一层或多一层无关父文件夹')
  }

  // Detect character slots touched.
  const touchedSlots = new Set()
  for (const p of lowerRuntime) {
    const m = p.match(/_chainsaw\/character\/ch\/(cha[0-6])\//u)
    if (m) touchedSlots.add(m[1])
  }
  const character = target ? profile.characters?.[target] : null
  if (character) {
    if (touchedSlots.size === 0) {
      addCheck(checks, 're4r-slot', 'warn', '未命中标准角色槽位路径', `期望前缀 ${character.pathPrefixes?.[0]}（若是全局脚本/物理 MOD 可忽略）`)
    } else if (touchedSlots.size === 1 && touchedSlots.has(character.slot)) {
      addCheck(checks, 're4r-slot', 'pass', `角色槽位精准匹配 ${character.slot}`, `仅覆盖 ${character.zh}（${character.slot}），未越界修改其他角色`)
    } else {
      const others = [...touchedSlots].filter((s) => s !== character.slot)
      addCheck(
        checks,
        're4r-slot',
        others.length > 0 && !touchedSlots.has(character.slot) ? 'fail' : 'warn',
        '角色槽位存在不匹配或跨角色路径',
        `期望 ${character.slot}，实际涉及：${[...touchedSlots].join('、')}`,
      )
    }
  }

  if (luaFiles.length > 0) {
    const badLua = luaFiles.filter((p) => !p.startsWith('reframework/autorun/'))
    if (badLua.length === 0) {
      addCheck(checks, 'reframework-lua', 'pass', 'REFramework 脚本路径规范', `需要 REFramework 运行环境：${luaFiles.join('、')}`)
    } else {
      addCheck(checks, 'reframework-lua', 'warn', '部分 Lua 脚本不在 reframework/autorun/', badLua.join('、'))
    }
  }

  // Optional live Fluffy installed.ini conflict audit!
  const conflicts = []
  if (installedIniPath) {
    const installed = parseFluffyInstalledIni(installedIniPath)
    if (installed) {
      const candSet = new Set(lowerRuntime)
      const selfSectionNames = new Set(components.map((c) => (c.dir ? basenameOfZipPath(c.dir) : c.name).toLowerCase()))
      for (const sec of installed.sections) {
        if (selfSectionNames.has(sec.name.toLowerCase())) continue
        const overlap = sec.files.filter((f) => candSet.has(f.toLowerCase()))
        if (overlap.length > 0) {
          conflicts.push({ section: sec.name, overlapCount: overlap.length, sample: overlap.slice(0, 5) })
        }
      }
      if (conflicts.length === 0) {
        addCheck(checks, 'fluffy-conflict', 'pass', '与当前 Fluffy 已启用 MOD 无文件冲突', `已对比 ${installed.sections.length} 个已启用段`)
      } else {
        const desc = conflicts.map((c) => `[${c.section}]（重叠 ${c.overlapCount} 个文件）`).join('；')
        addCheck(checks, 'fluffy-conflict', 'warn', '检测到与当前已启用 MOD 存在路径互斥冲突', `启用本包前应先停用：${desc}`)
      }
    }
  }

  if (masterDiff) {
    addCheck(
      checks,
      'master-diff',
      masterDiff.missingFromCandidate.length === 0 ? 'pass' : 'warn',
      '与参考包文件清单对比',
      `共有 ${masterDiff.sharedCount} 项，参考独有 ${masterDiff.missingFromCandidate.length} 项，候选独有 ${masterDiff.extraInCandidate.length} 项`,
    )
  }

  return {
    mode: 'model',
    componentCount: components.length,
    components: components.map((c) => ({ dir: c.dir, name: c.name, version: c.version, isAddon: c.isAddon, addonfor: c.addonfor, runtimeCount: c.runtimeFiles.length })),
    touchedSlots: [...touchedSlots],
    meshCount: meshFiles.length,
    mdfCount: mdfFiles.length,
    texCount: texFiles.length,
    chainCount: chainFiles.length,
    luaCount: luaFiles.length,
    conflicts,
  }
}

export function verifyPackage({
  candidatePath,
  game = 'auto',
  target: rawTarget = null,
  masterPath = null,
  installedIniPath = null,
  dataDir = null,
  sevenZipPath = null,
}) {
  const snapshot = readPackageSnapshot(candidatePath, { sevenZipPath })
  const detectedGame = detectGameFromEntries(snapshot.entries)
  const gameId = (!game || game === 'auto') ? (detectedGame || 're6') : game
  const profile = getProfile(gameId, dataDir)

  let target = null
  if (rawTarget && String(rawTarget).trim() !== '') {
    target = profile.detectTarget(String(rawTarget).trim())
    if (!target) {
      throw new Error(`在 ${profile.zhName}（${profile.id}）中无法识别目标角色“${rawTarget}”。`)
    }
  } else {
    target = profile.inferTargetFromEntries(snapshot.entries) ?? profile.detectTarget(path.basename(snapshot.source))
  }

  const checks = []
  addCheck(checks, 'archive-readable', 'pass', '压缩包/目录可读', `${snapshot.container}（backend=${snapshot.backend}），共 ${snapshot.entries.length} 个文件`)

  let masterDiff = null
  if (masterPath) {
    try {
      masterDiff = computeMasterDiff(snapshot.entries, masterPath, { sevenZipPath })
    } catch (error) {
      addCheck(checks, 'master-diff', 'warn', '无法读取对比母版', error instanceof Error ? error.message : String(error))
    }
  }

  let details
  if (profile.id === 're6') {
    details = verifyRe6Package(snapshot, profile, target, checks, masterDiff)
  } else if (profile.id === 're4r') {
    details = verifyRe4rPackage(snapshot, profile, target, checks, masterDiff, { installedIniPath })
  } else {
    addCheck(checks, 'generic-files', snapshot.entries.length > 0 ? 'pass' : 'fail', '文件非空检查', `共 ${snapshot.entries.length} 个文件`)
    details = { mode: 'model', fileCount: snapshot.entries.length }
  }

  const failCount = checks.filter((c) => c.level === 'fail').length
  const warnCount = checks.filter((c) => c.level === 'warn').length
  const passCount = checks.filter((c) => c.level === 'pass').length
  const passed = failCount === 0

  const statusText = passed ? (warnCount === 0 ? '通过（无告警）' : `通过（含 ${warnCount} 项告警）`) : `未通过（${failCount} 项失败，${warnCount} 项告警）`
  const targetLabel = target && profile.characters?.[target]
    ? `${profile.characters[target].zh}（${profile.characters[target].en}，${profile.characters[target].slot}）`
    : (target || '未识别')

  const lines = [
    `MOD 离线预校验 | ${profile.zhName}（${profile.id}）| ${path.basename(snapshot.source)} | 目标：${targetLabel} | 结果：${statusText}`,
    ...checks.map((c) => `[${c.level.toUpperCase()}] ${c.title}：${c.detail}`),
  ]

  return {
    ok: true,
    passed,
    status: statusText,
    game: profile.id,
    gameName: profile.zhName,
    target,
    candidatePath: snapshot.source,
    container: snapshot.container,
    backend: snapshot.backend,
    counts: { pass: passCount, warn: warnCount, fail: failCount },
    checks,
    details,
    masterDiff,
    summary: lines.join('\n'),
  }
}
