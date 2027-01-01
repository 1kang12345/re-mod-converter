#!/usr/bin/env node
/**
 * Multi-game MOD Assistant · MCP stdio server (zero-dependency JSON-RPC 2.0).
 *
 * Exposes:
 *   - `mod_assistant`: universal multi-game entry (RE6, RE4R, custom profiles)
 *   - `re6_mod`:       backward-compatible alias defaulting to game="re6"
 *
 * Returns both human-readable text `content` and machine-readable `structuredContent`.
 * Writes only JSON-RPC messages to stdout; diagnostics go to stderr.
 */
import fs from 'node:fs'
import process from 'node:process'
import readline from 'node:readline'
import {
  runModTool,
  TOOL_NAME,
  COMPAT_TOOL_NAME,
  TOOL_DESCRIPTION,
  COMPAT_TOOL_DESCRIPTION,
  TOOL_INPUT_SCHEMA,
} from './lib/tool.js'

const PACKAGE_JSON = JSON.parse(fs.readFileSync(new URL('./package.json', import.meta.url), 'utf8'))
const SERVER_NAME = 'mod-assistant'
const SERVER_VERSION = PACKAGE_JSON.version

const SUPPORTED_PROTOCOL_VERSIONS = ['2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05']
const DEFAULT_PROTOCOL_VERSION = '2025-06-18'

const INSTRUCTIONS = [
  'mod_assistant（及兼容别名 re6_mod）是多游戏 MOD 体检、方案规划与离线预校验助手（内置 RE6、RE4R，支持自定义 Profile）。只读分析与生成方案，不改模型、不打包、不安装、不启动游戏。',
  '常用动作：inspect（只读深度体检 PMX 骨骼/姿态/权重/材质/贴图与 X→Y 骨名预映射）、plan（生成定制方案 Markdown 与可选映射 JSON）、verify（离线校验候选包与冲突）、register_master（登记本地母版）、masters（查母版与游戏列表）、knowledge（总览报告）、scan（重扫案例库）。',
  '若 plan 返回受阻状态，请如实向用户展示全部阻断原因（例如通过 --master 或 register_master 指定母版），不得编造槽位或跳过合同确认。',
].join('\n')

function send(message) {
  process.stdout.write(`${JSON.stringify(message)}\n`)
}

function sendResult(id, result) {
  send({ jsonrpc: '2.0', id, result })
}

function sendError(id, code, message, data) {
  const error = { code, message }
  if (data !== undefined) error.data = data
  send({ jsonrpc: '2.0', id, error })
}

function compactStructuredResult(result) {
  const out = { ...result }
  // Avoid duplicating multi-hundred-line markdown or huge raw bone arrays in structuredContent.
  delete out.planMarkdown
  delete out.markdown
  if (out.skeletonMapping) {
    out.skeletonSummary = out.skeletonMapping.stats
    delete out.skeletonMapping
  }
  if (out.modelInfo?.selected?.stats?.bones) {
    out.modelInfo = {
      container: out.modelInfo.container,
      backend: out.modelInfo.backend,
      source: out.modelInfo.source,
      selectedLabel: out.modelInfo.selected.label,
      selectedSize: out.modelInfo.selected.size,
      vertexCount: out.modelInfo.selected.stats.vertexCount,
      triangleCount: out.modelInfo.selected.stats.triangleCount,
      materialCount: out.modelInfo.selected.stats.materialCount,
      boneCount: out.modelInfo.selected.stats.boneCount,
      pose: out.modelInfo.selected.stats.pose,
    }
  }
  return out
}

async function handleMessage(message) {
  if (message === null || typeof message !== 'object') return
  if (Array.isArray(message)) {
    for (const item of message) await handleMessage(item)
    return
  }
  const { id, method, params } = message
  const isNotification = id === undefined || id === null

  if (typeof method !== 'string') {
    if (!isNotification) sendError(id, -32600, 'Invalid Request')
    return
  }
  if (isNotification) return

  try {
    switch (method) {
      case 'initialize': {
        const requested = params && typeof params.protocolVersion === 'string' ? params.protocolVersion : ''
        const protocolVersion = SUPPORTED_PROTOCOL_VERSIONS.includes(requested) ? requested : DEFAULT_PROTOCOL_VERSION
        sendResult(id, {
          protocolVersion,
          capabilities: { tools: { listChanged: false } },
          serverInfo: { name: SERVER_NAME, version: SERVER_VERSION },
          instructions: INSTRUCTIONS,
        })
        return
      }
      case 'ping':
        sendResult(id, {})
        return
      case 'tools/list':
        sendResult(id, {
          tools: [
            {
              name: TOOL_NAME,
              description: TOOL_DESCRIPTION,
              inputSchema: TOOL_INPUT_SCHEMA,
            },
            {
              name: COMPAT_TOOL_NAME,
              description: COMPAT_TOOL_DESCRIPTION,
              inputSchema: TOOL_INPUT_SCHEMA,
            },
          ],
        })
        return
      case 'tools/call': {
        const name = params && typeof params.name === 'string' ? params.name : ''
        if (name !== TOOL_NAME && name !== COMPAT_TOOL_NAME) {
          sendError(id, -32602, `Unknown tool: ${name || '(none)'}. Available: ${TOOL_NAME}, ${COMPAT_TOOL_NAME}`)
          return
        }
        const toolArgs = params && params.arguments !== null && typeof params.arguments === 'object' ? params.arguments : {}
        const result = await runModTool(toolArgs, { defaultGame: 're6' })
        const text = typeof result.message === 'string' ? result.message : JSON.stringify(result)
        sendResult(id, {
          content: [{ type: 'text', text }],
          structuredContent: compactStructuredResult(result),
          isError: result.ok !== true,
        })
        return
      }
      case 'resources/list':
        sendResult(id, { resources: [] })
        return
      case 'prompts/list':
        sendResult(id, { prompts: [] })
        return
      default:
        sendError(id, -32601, `Method not found: ${method}`)
        return
    }
  } catch (error) {
    sendError(id, -32603, `Internal error: ${error instanceof Error ? error.message : String(error)}`)
  }
}

function main() {
  const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity })
  rl.on('line', (line) => {
    const trimmed = line.trim()
    if (trimmed === '') return
    let message
    try {
      message = JSON.parse(trimmed)
    } catch {
      sendError(null, -32700, 'Parse error')
      return
    }
    handleMessage(message).catch((error) => {
      process.stderr.write(`${SERVER_NAME}: ${error instanceof Error ? error.stack || error.message : String(error)}\n`)
    })
  })
  rl.on('close', () => {
    process.exitCode = 0
  })
  process.on('SIGINT', () => process.exit(0))
  process.on('SIGTERM', () => process.exit(0))
}

main()
