/**
 * Backward-compatible RE6 knowledge exports derived from `./profiles/re6.js`.
 *
 * All personal author paths and hardcoded private master archives have been
 * stripped; runtime masters are now resolved via `./registry.js` and local
 * scanning (`./scanner.js`).
 */
import { re6Profile } from './profiles/re6.js'

export const CHARACTER_ORDER = re6Profile.characterOrder

export const ALIASES = Object.fromEntries(
  re6Profile.characterOrder.map((id) => [id, re6Profile.characters[id].aliases]),
)

export const VOICE_PAIRING = Object.fromEntries(
  re6Profile.characterOrder.map((id) => [id, re6Profile.characters[id].voice]),
)

export const CHARACTERS = re6Profile.characters

const ada51 = re6Profile.pipelines[re6Profile.defaultPipeline]

export const MODEL_RULES = {
  requiredWork: ada51.requiredWork,
  forbiddenV1: ada51.forbiddenV1,
  offlineGates: ada51.offlineGates,
  feedbackRules: ada51.feedbackRules,
  limits: ada51.limits,
  prohibitedMasters: [],
  feedbackPlaybook: ada51.feedbackPlaybook,
}

export const VOICE_RULES = {
  pairingText: re6Profile.voiceRules.pairingText,
  method: re6Profile.voiceRules.method,
  slotDefaults: re6Profile.voiceRules.slotDefaults,
  evidence: re6Profile.voiceRules.verification,
  referenceByTarget: {},
}

export const PREFERRED_MASTER_STATUS = '计划建议，仍须在任务合同中由用户确认；只继承通用架构与打包方法，不得继承任何角色专属修正。'
