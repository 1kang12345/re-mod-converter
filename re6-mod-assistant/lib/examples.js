/**
 * Backward-compatible facade over `./scanner.js` and `./profiles/re6.js`.
 */
import { re6Profile } from './profiles/re6.js'
export {
  INDEX_VERSION,
  normalizeMatch,
  decodeTextBuffer,
  parseModinfoText,
  targetDisplay,
  parseSourceName,
  walkFiles,
  computeFingerprint,
  scanExamples,
  loadIndex,
  modelRecordsFor,
  voiceRecordsFor,
} from './scanner.js'

export function detectTarget(text, entries) {
  return re6Profile.detectTarget(text, entries)
}

export function inferTargetFromArcNames(arcNames) {
  return re6Profile.inferTargetFromEntries(arcNames)
}

export function inferTargetFromVoiceArc(arcName) {
  return re6Profile.inferTargetFromEntries([arcName])
}
