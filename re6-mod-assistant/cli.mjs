#!/usr/bin/env node
/**
 * Multi-game MOD planning, inspection, and offline verification CLI (zero-dependency).
 *
 * Usage:
 *   node cli.mjs inspect --source "<pmx/dir/zip/rar>" [--game re6|re4r] [--pipeline <id>] [--json]
 *   node cli.mjs plan --source "<path>" --target <char> [--game re6|re4r] [--pipeline <id>] [--master "<path>"] [--write-preset] [--dry-run] [--json]
 *   node cli.mjs verify --candidate "<zip/rar/7z/dir>" [--game auto|re6|re4r] [--target <char>] [--master "<path>"] [--installed-ini "<path>"] [--json]
 *   node cli.mjs register_master --game <re6|re4r> --target <char> --master "<path>" [--notes "..."] [--json]
 *   node cli.mjs masters [--game <re6|re4r>] [--target <char>] [--json]
 *   node cli.mjs knowledge [--game re6|re4r] [--target <char>] [--refresh] [--json]
 *   node cli.mjs scan [--game re6|re4r] [--json]
 *   node cli.mjs help
 */
import process from 'node:process'
import { runModTool, TOOL_NAME } from './lib/tool.js'
import { listProfiles } from './lib/profiles/index.js'

function buildHelp() {
  const profiles = listProfiles()
  const gameLines = profiles.map((p) => {
    const chars = p.characterOrder.map((id) => `${p.characters[id].zh}(${p.characters[id].slot})`).join('、')
    return `  - ${p.id}（${p.zhName}，路线：${Object.keys(p.pipelines || {}).join('/')}）：${chars}`
  }).join('\n')

  return `多游戏 MOD 体检、方案规划与离线预校验助手（mod_assistant / 兼容 re6_mod）

用法：
  node cli.mjs inspect --source "<模型或语音路径>" [--game re6|re4r] [--pipeline <id>] [--json]
  node cli.mjs plan --source "<模型或语音路径>" --target <角色> [--game re6|re4r] [--master "<母版>"] [--write-preset] [--dry-run] [--json]
  node cli.mjs verify --candidate "<候选包路径>" [--game auto|re6|re4r] [--target <角色>] [--master "<母版>"] [--installed-ini "<ini>"] [--json]
  node cli.mjs register_master --game <re6|re4r> --target <角色> --master "<母版路径>" [--notes "..."] [--json]
  node cli.mjs masters [--game <re6|re4r>] [--target <角色>] [--json]
  node cli.mjs knowledge [--game re6|re4r] [--target <角色>] [--refresh] [--json]
  node cli.mjs scan [--game re6|re4r] [--json]
  node cli.mjs help

位置参数兼容：
  node cli.mjs plan "<源路径>" <角色>
  node cli.mjs inspect "<源路径>"
  node cli.mjs verify "<候选包路径>" [<角色>]

内置游戏与目标：
${gameLines}

选项：
  --game, -g <id>          游戏 ID 或别名（默认 re6；verify 默认 auto）
  --source, -s <path>      模型源（.pmx/目录/.zip/.rar/.7z）或语音源
  --target, -t <角色>      目标角色（中文/英文/槽位）
  --kind, -k <kind>        auto（默认）/ model / voice
  --pipeline, -p <id>      制作路线预设（如 ada51 / custom / fluffy_re_engine）
  --master, -m <path>      显式指定母版包路径（或 register_master 要登记的母版）
  --candidate, -c <path>   verify 待校验包路径
  --installed-ini <path>   RE4R Fluffy installed.ini 路径（冲突检测）
  --notes <text>           register_master 备注
  --write-preset           plan 同时导出 X→Y 骨名预映射 JSON 预设
  --dry-run                plan 不落盘，只输出摘要与 JSON
  --refresh                忽略缓存重扫案例库
  --json                   输出完整结构化 JSON
  --data-dir <dir>         数据根目录（默认 %USERPROFILE%\\RE6ModAssistant）
  --examples-dir <dir>     覆盖案例目录
  --game-dir <dir>         覆盖游戏根目录
  --seven-zip <path>       覆盖 7z.exe 路径
  -h, --help               显示本帮助
`
}

function parseArgs(argv) {
  const flags = {}
  const positional = []
  const takesValue = new Set([
    'game', 'source', 'target', 'kind', 'pipeline', 'master', 'candidate',
    'installed-ini', 'notes', 'data-dir', 'examples-dir', 'game-dir', 'seven-zip',
  ])
  const shortMap = {
    '-g': 'game',
    '-s': 'source',
    '-t': 'target',
    '-k': 'kind',
    '-p': 'pipeline',
    '-m': 'master',
    '-c': 'candidate',
  }

  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i]
    if (token === '--') {
      positional.push(...argv.slice(i + 1))
      break
    }
    if (token === '-h' || token === '--help') { flags.help = true; continue }
    if (token === '--refresh') { flags.refresh = true; continue }
    if (token === '--json') { flags.json = true; continue }
    if (token === '--write-preset') { flags['write-preset'] = true; continue }
    if (token === '--dry-run') { flags['dry-run'] = true; continue }
    if (shortMap[token]) { flags[shortMap[token]] = argv[++i]; continue }
    if (token.startsWith('--') && token.includes('=')) {
      const eq = token.indexOf('=')
      const name = token.slice(2, eq)
      const value = token.slice(eq + 1)
      if (takesValue.has(name)) { flags[name] = value; continue }
    }
    if (token.startsWith('--')) {
      const name = token.slice(2)
      if (takesValue.has(name)) { flags[name] = argv[++i]; continue }
      flags[name] = true
      continue
    }
    positional.push(token)
  }
  return { flags, positional }
}

async function main() {
  const { flags, positional } = parseArgs(process.argv.slice(2))
  const action = (positional.shift() || '').toLowerCase()

  if (flags.help || !action || action === 'help' || action === '--help') {
    process.stdout.write(buildHelp())
    return 0
  }
  const validActions = ['inspect', 'plan', 'verify', 'masters', 'register_master', 'knowledge', 'scan']
  if (!validActions.includes(action)) {
    process.stderr.write(`未知 action：${action}\n\n${buildHelp()}`)
    return 2
  }

  if (action === 'plan') {
    if (!flags.source && positional.length) flags.source = positional.shift()
    if (!flags.target && positional.length) flags.target = positional.shift()
  } else if (action === 'inspect') {
    if (!flags.source && positional.length) flags.source = positional.shift()
  } else if (action === 'verify') {
    if (!flags.candidate && positional.length) flags.candidate = positional.shift()
    if (!flags.target && positional.length) flags.target = positional.shift()
  } else if (action === 'knowledge' && !flags.target && positional.length) {
    flags.target = positional.shift()
  }

  const config = {}
  if (typeof flags['data-dir'] === 'string') config.dataDir = flags['data-dir']
  if (typeof flags['examples-dir'] === 'string') config.examplesDir = flags['examples-dir']
  if (typeof flags['game-dir'] === 'string') config.gameDir = flags['game-dir']
  if (typeof flags['seven-zip'] === 'string') config.sevenZipPath = flags['seven-zip']
  if (typeof flags['installed-ini'] === 'string') config.installedIni = flags['installed-ini']

  const args = { action }
  if (typeof flags.game === 'string' && flags.game.trim() !== '') args.game = flags.game
  else if (action === 'verify') args.game = 'auto'
  if (typeof flags.source === 'string' && flags.source.trim() !== '') args.source = flags.source
  if (typeof flags.target === 'string' && flags.target.trim() !== '') args.target = flags.target
  if (typeof flags.kind === 'string' && flags.kind.trim() !== '') args.kind = flags.kind
  if (typeof flags.pipeline === 'string' && flags.pipeline.trim() !== '') args.pipeline = flags.pipeline
  if (typeof flags.master === 'string' && flags.master.trim() !== '') args.master = flags.master
  if (typeof flags.candidate === 'string' && flags.candidate.trim() !== '') args.candidate = flags.candidate
  if (typeof flags['installed-ini'] === 'string' && flags['installed-ini'].trim() !== '') args.installedIni = flags['installed-ini']
  if (typeof flags.notes === 'string' && flags.notes.trim() !== '') args.notes = flags.notes
  if (flags['write-preset'] === true) args.writePreset = true
  if (flags['dry-run'] === true) args.dryRun = true
  if (flags.refresh === true) args.refresh = true

  const result = await runModTool(args, { config })

  if (flags.json) {
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`)
  } else if (typeof result.message === 'string') {
    process.stdout.write(`${result.message}\n`)
  } else {
    process.stdout.write(`${JSON.stringify(result)}\n`)
  }
  return result.ok === true ? 0 : 1
}

main().then((code) => {
  process.exitCode = code
}).catch((error) => {
  process.stderr.write(`${TOOL_NAME} CLI 失败：${error instanceof Error ? error.stack || error.message : String(error)}\n`)
  process.exitCode = 1
})
