/**
 * Thin DSH host plugin wrapper delegating directly to `../lib/tool.js`.
 *
 * Eliminates the prior 180-line code duplication between DSH `index.js` and
 * `lib/tool.js` while keeping both `mod_assistant` and legacy `re6_mod` tools.
 */
import {
  runModTool,
  TOOL_NAME,
  COMPAT_TOOL_NAME,
  TOOL_DESCRIPTION,
  COMPAT_TOOL_DESCRIPTION,
  TOOL_INPUT_SCHEMA,
} from '../lib/tool.js'

export const name = 're6-mod-assistant'
export const inject = ['tools']

function createHostTool(toolName, description, rawConfig) {
  return {
    name: toolName,
    description,
    parameters: TOOL_INPUT_SCHEMA,
    output: {
      schema: {
        type: 'object',
        properties: {
          ok: { type: 'boolean' },
          action: { type: 'string' },
          message: { type: 'string' },
        },
        required: ['ok', 'action', 'message'],
        additionalProperties: true,
      },
      render: (_args, value) => [{ type: 'text', text: typeof value?.message === 'string' ? value.message : JSON.stringify(value) }],
    },
    async execute(rawArgs, exec) {
      return runModTool(rawArgs, { config: rawConfig, signal: exec?.signal, defaultGame: 're6' })
    },
  }
}

export function apply(ctx, rawConfig = {}) {
  const primary = createHostTool(TOOL_NAME, TOOL_DESCRIPTION, rawConfig)
  const compat = createHostTool(COMPAT_TOOL_NAME, COMPAT_TOOL_DESCRIPTION, rawConfig)
  ctx.effect(() => {
    const disposePrimary = ctx.tools.register(primary)
    const disposeCompat = ctx.tools.register(compat)
    return () => {
      if (typeof disposeCompat === 'function') disposeCompat()
      if (typeof disposePrimary === 'function') disposePrimary()
    }
  })
}
