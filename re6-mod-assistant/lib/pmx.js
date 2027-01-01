/**
 * Dependency-free PMX 2.0/2.1 metadata reader.
 *
 * It walks the binary structure only far enough to report model stats,
 * material metadata, vertex-weight usage and pose hints. It never edits a PMX
 * and never interprets MMD physics.
 */
import fs from 'node:fs'

const INDEX_BYTES = [1, 2, 4]
const WEIGHT_TYPE_NAMES = ['BDEF1', 'BDEF2', 'BDEF4', 'SDEF', 'QDEF']

function createReader(buffer) {
  let cursor = 0
  const need = (count) => {
    if (!Number.isInteger(count) || count < 0) throw new Error('PMX 读取长度无效')
    if (cursor + count > buffer.length) throw new Error(`PMX 数据在偏移 ${cursor} 处被截断`)
  }
  return {
    get offset() { return cursor },
    need,
    skip(count) {
      if (!Number.isInteger(count) || count < 0) throw new Error('PMX 跳过长度无效')
      need(count)
      cursor += count
    },
    u8() { need(1); const value = buffer.readUInt8(cursor); cursor += 1; return value },
    u16() { need(2); const value = buffer.readUInt16LE(cursor); cursor += 2; return value },
    i8() { need(1); const value = buffer.readInt8(cursor); cursor += 1; return value },
    i16() { need(2); const value = buffer.readInt16LE(cursor); cursor += 2; return value },
    i32() { need(4); const value = buffer.readInt32LE(cursor); cursor += 4; return value },
    f32() { need(4); const value = buffer.readFloatLE(cursor); cursor += 4; return value },
    bytes(count) { need(count); const value = buffer.subarray(cursor, cursor + count); cursor += count; return value },
    readVertexIndices(count, indexByteSize) {
      if (!Number.isInteger(count) || count < 0) throw new Error('PMX 面索引数为负')
      if (count === 0) return new Uint32Array(0)
      const byteLength = count * indexByteSize
      need(byteLength)
      const start = cursor
      const indices = new Uint32Array(count)
      if (indexByteSize === 1) {
        for (let i = 0; i < count; i += 1) indices[i] = buffer[start + i]
      } else if (indexByteSize === 2) {
        for (let i = 0; i < count; i += 1) indices[i] = buffer.readUInt16LE(start + i * 2)
      } else if (indexByteSize === 4) {
        // PMX 4-byte vertex indices are signed, but we keep the bit pattern in
        // Uint32Array; negative values simply fail the < vertexCount check.
        for (let i = 0; i < count; i += 1) indices[i] = buffer.readUInt32LE(start + i * 4)
      } else {
        throw new Error(`PMX 顶点索引宽度不受支持：${indexByteSize}`)
      }
      cursor += byteLength
      return indices
    },
  }
}

function readSignedIndex(reader, size) {
  if (size === 1) return reader.i8()
  if (size === 2) return reader.i16()
  if (size === 4) return reader.i32()
  throw new Error(`PMX 索引宽度不受支持：${size}`)
}

function decodeText(reader, encoding) {
  const byteLength = reader.i32()
  if (byteLength < 0) throw new Error('PMX 文本长度为负')
  const bytes = reader.bytes(byteLength)
  const text = encoding === 0 ? bytes.toString('utf16le') : bytes.toString('utf8')
  return text.replaceAll('\0', '').trim()
}

function indexSize(globals, index) {
  const size = globals[index]
  if (!INDEX_BYTES.includes(size)) throw new Error(`PMX 索引宽度不受支持：${size}`)
  return size
}

const OVERLAY_PATTERN = /表情|目hl|目影|目高|目光|照れ|星目|体s|发\+|髮\+|轮廓|輪郭|outline|biaoq|ハイライト|highlight/i
const TRANSLUCENT_PATTERN = /半透|透明|alpha|glass|透|lace|レース/i

const POSE_ALIASES = {
  leftUpper: ['左腕', '腕l', 'arml', 'leftarm', 'upperarml', 'leftupperarm', 'lupperarm', 'larm', 'shoulderl', 'leftshoulder'],
  rightUpper: ['右腕', '腕r', 'armr', 'rightarm', 'upperarmr', 'rightupperarm', 'rupperarm', 'rarm', 'shoulderr', 'rightshoulder'],
  leftElbow: ['左ひじ', '左肘', 'elbowl', 'leftelbow', 'lowerarml', 'leftlowerarm', 'llowerarm', 'lowarml', 'forearml', 'leftforearm', 'lforearm'],
  rightElbow: ['右ひじ', '右肘', 'elbowr', 'rightelbow', 'lowerarmr', 'rightlowerarm', 'rlowerarm', 'lowarmr', 'forearmr', 'rightforearm', 'rforearm'],
}

function normalizeBoneName(name) {
  return String(name || '').toLowerCase().replace(/[\s_\-.]+/g, '')
}

function findBoneByAliases(boneLookup, aliases) {
  for (const alias of aliases) {
    const found = boneLookup.get(normalizeBoneName(alias))
    if (found) return found
  }
  return null
}

function round2(value) {
  const rounded = Math.round(value * 100) / 100
  return Object.is(rounded, -0) ? 0 : rounded
}

function armAngleDegrees(upper, elbow) {
  if (!upper || !elbow) return null
  const dx = elbow.position[0] - upper.position[0]
  const dy = elbow.position[1] - upper.position[1]
  const dz = elbow.position[2] - upper.position[2]
  if (Math.hypot(dx, dy, dz) < 1e-9) return null
  const angle = Math.atan2(Math.abs(dy), Math.hypot(dx, dz)) * (180 / Math.PI)
  return round2(dy < 0 ? -angle : angle)
}

function detectPose(bones) {
  const lookup = new Map()
  for (const bone of bones) {
    for (const value of [bone.name, bone.nameEn]) {
      const key = normalizeBoneName(value)
      if (key && !lookup.has(key)) lookup.set(key, bone)
    }
  }
  const leftUpper = findBoneByAliases(lookup, POSE_ALIASES.leftUpper)
  const rightUpper = findBoneByAliases(lookup, POSE_ALIASES.rightUpper)
  const leftElbow = findBoneByAliases(lookup, POSE_ALIASES.leftElbow)
  const rightElbow = findBoneByAliases(lookup, POSE_ALIASES.rightElbow)
  const leftArmAngleDeg = armAngleDegrees(leftUpper, leftElbow)
  const rightArmAngleDeg = armAngleDegrees(rightUpper, rightElbow)
  const angles = [leftArmAngleDeg, rightArmAngleDeg].filter((value) => typeof value === 'number')

  if (angles.length === 0) {
    return {
      detected: 'unknown',
      leftArmAngleDeg,
      rightArmAngleDeg,
      note: '未识别到上臂/肘部骨骼，无法判断 T-pose/A-pose。',
    }
  }
  const maxAbs = Math.max(...angles.map((angle) => Math.abs(angle)))
  const meanDownward = angles.reduce((sum, angle) => sum + (-angle), 0) / angles.length
  if (maxAbs < 15) {
    return {
      detected: 'T-pose',
      leftArmAngleDeg,
      rightArmAngleDeg,
      note: `双臂接近水平（平均偏离水平面 ${(angles.reduce((s, a) => s + Math.abs(a), 0) / angles.length).toFixed(1)}°），按 T-pose 处理。`,
    }
  }
  if (meanDownward >= 15 && meanDownward <= 68 && angles.every((angle) => angle <= -5)) {
    return {
      detected: 'A-pose',
      leftArmAngleDeg,
      rightArmAngleDeg,
      note: `双臂向下倾斜（平均下垂 ${meanDownward.toFixed(1)}°），按 A-pose 处理。`,
    }
  }
  return {
    detected: 'unknown',
    leftArmAngleDeg,
    rightArmAngleDeg,
    note: `双臂与水平面夹角（左 ${leftArmAngleDeg ?? '未知'}° / 右 ${rightArmAngleDeg ?? '未知'}°），超出标准 T-pose/A-pose 判定范围。`,
  }
}

/**
 * @param {Buffer} buffer
 */
export function parsePmxBuffer(buffer) {
  if (!Buffer.isBuffer(buffer) || buffer.length < 9) throw new Error('不是有效的 PMX 文件（文件过短）')
  if (buffer.subarray(0, 4).toString('ascii') !== 'PMX ') throw new Error('不是 PMX 文件（缺少 PMX 魔数）')
  const reader = createReader(buffer)
  reader.skip(4)
  const version = reader.f32()
  if (version < 1.99 || version > 2.2) throw new Error(`不支持的 PMX 版本：${version}`)
  const globalCount = reader.u8()
  if (globalCount < 8) throw new Error('PMX 全局设置数量不足')
  const globals = [...reader.bytes(globalCount)]
  const encoding = globals[0] === 1 ? 1 : 0
  const additionalUv = globals[1]
  const vertexIndexSize = indexSize(globals, 2)
  const textureIndexSize = indexSize(globals, 3)
  const materialIndexSize = indexSize(globals, 4)
  const boneIndexSize = indexSize(globals, 5)
  const morphIndexSize = indexSize(globals, 6)
  const rigidbodyIndexSize = indexSize(globals, 7)

  const modelName = decodeText(reader, encoding)
  const modelNameUniversal = decodeText(reader, encoding)
  const comment = decodeText(reader, encoding)
  decodeText(reader, encoding)

  const vertexCount = reader.i32()
  if (vertexCount < 0) throw new Error('PMX 顶点数为负')

  const boneStats = new Map()
  const weightTypeCounts = { BDEF1: 0, BDEF2: 0, BDEF4: 0, SDEF: 0, QDEF: 0 }
  let unweightedVertices = 0
  let over4BonesVertices = 0
  let maxBonesPerVertex = 0
  let minX = Infinity
  let minY = Infinity
  let minZ = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  let maxZ = -Infinity

  const pairBones = [0, 0, 0, 0]
  const pairWeights = [0, 0, 0, 0]
  const uniqueBones = [0, 0, 0, 0]
  const uniqueWeights = [0, 0, 0, 0]

  for (let i = 0; i < vertexCount; i += 1) {
    const x = reader.f32()
    const y = reader.f32()
    const z = reader.f32()
    if (x < minX) minX = x
    if (x > maxX) maxX = x
    if (y < minY) minY = y
    if (y > maxY) maxY = y
    if (z < minZ) minZ = z
    if (z > maxZ) maxZ = z
    reader.skip(12 + 8 + additionalUv * 16)

    const weightType = reader.u8()
    if (weightType > 4) throw new Error(`不支持的 PMX 顶点权重类型：${weightType}`)
    weightTypeCounts[WEIGHT_TYPE_NAMES[weightType]] += 1

    let pairCount = 0
    if (weightType === 0) {
      pairBones[0] = readSignedIndex(reader, boneIndexSize)
      pairWeights[0] = 1
      pairCount = 1
    } else if (weightType === 1) {
      pairBones[0] = readSignedIndex(reader, boneIndexSize)
      pairBones[1] = readSignedIndex(reader, boneIndexSize)
      const w1 = reader.f32()
      pairWeights[0] = w1
      pairWeights[1] = 1 - w1
      pairCount = 2
    } else if (weightType === 2 || weightType === 4) {
      for (let j = 0; j < 4; j += 1) pairBones[j] = readSignedIndex(reader, boneIndexSize)
      for (let j = 0; j < 4; j += 1) pairWeights[j] = reader.f32()
      pairCount = 4
    } else {
      pairBones[0] = readSignedIndex(reader, boneIndexSize)
      pairBones[1] = readSignedIndex(reader, boneIndexSize)
      const w1 = reader.f32()
      pairWeights[0] = w1
      pairWeights[1] = 1 - w1
      reader.skip(36)
      pairCount = 2
    }
    reader.skip(4)

    let uniqueCount = 0
    for (let j = 0; j < pairCount; j += 1) {
      const boneIndex = pairBones[j]
      const weight = pairWeights[j]
      if (boneIndex < 0 || !(weight > 1e-6)) continue
      let found = -1
      for (let k = 0; k < uniqueCount; k += 1) {
        if (uniqueBones[k] === boneIndex) {
          found = k
          break
        }
      }
      if (found >= 0) {
        uniqueWeights[found] += weight
      } else {
        uniqueBones[uniqueCount] = boneIndex
        uniqueWeights[uniqueCount] = weight
        uniqueCount += 1
      }
    }

    if (uniqueCount === 0) unweightedVertices += 1
    if (uniqueCount > 4) over4BonesVertices += 1
    if (uniqueCount > maxBonesPerVertex) maxBonesPerVertex = uniqueCount
    for (let j = 0; j < uniqueCount; j += 1) {
      const boneIndex = uniqueBones[j]
      let stat = boneStats.get(boneIndex)
      if (!stat) {
        stat = { vertexCount: 0, totalWeight: 0 }
        boneStats.set(boneIndex, stat)
      }
      stat.vertexCount += 1
      stat.totalWeight += uniqueWeights[j]
    }
  }

  const bounds = vertexCount > 0 && Number.isFinite(minX)
    ? {
        min: [minX, minY, minZ],
        max: [maxX, maxY, maxZ],
        size: [maxX - minX, maxY - minY, maxZ - minZ],
        height: maxY - minY,
      }
    : { min: [0, 0, 0], max: [0, 0, 0], size: [0, 0, 0], height: 0 }

  const faceIndexCount = reader.i32()
  if (faceIndexCount < 0) throw new Error('PMX 面索引数为负')
  const faces = reader.readVertexIndices(faceIndexCount, vertexIndexSize)

  const textureCount = reader.i32()
  if (textureCount < 0) throw new Error('PMX 贴图数为负')
  const textures = []
  for (let i = 0; i < textureCount; i += 1) textures.push(decodeText(reader, encoding))

  const materialCount = reader.i32()
  if (materialCount < 0) throw new Error('PMX 材质数为负')
  const materials = []
  const overlayNames = []
  const vertexStamp = new Int32Array(vertexCount)
  vertexStamp.fill(-1)
  let materialFaceCursor = 0

  for (let i = 0; i < materialCount; i += 1) {
    const localName = decodeText(reader, encoding)
    const nameEn = decodeText(reader, encoding)
    const diffuse = [reader.f32(), reader.f32(), reader.f32(), reader.f32()]
    const alpha = diffuse[3]
    reader.skip(12 + 4 + 12)
    const drawFlags = reader.u8()
    reader.skip(16 + 4)
    const textureIndex = readSignedIndex(reader, textureIndexSize)
    reader.skip(textureIndexSize)
    reader.skip(1)
    const toonReference = reader.u8()
    reader.skip(toonReference === 0 ? textureIndexSize : 1)
    decodeText(reader, encoding)
    const materialFaceIndexCount = reader.i32()
    if (materialFaceIndexCount < 0) throw new Error('PMX 材质面索引数为负')

    const faceStart = Math.min(materialFaceCursor, faceIndexCount)
    const faceEnd = Math.min(materialFaceCursor + materialFaceIndexCount, faceIndexCount)
    let uniqueVertexCount = 0
    for (let k = faceStart; k < faceEnd; k += 1) {
      const vertexIndex = faces[k]
      if (vertexIndex < vertexCount && vertexStamp[vertexIndex] !== i) {
        vertexStamp[vertexIndex] = i
        uniqueVertexCount += 1
      }
    }
    materialFaceCursor += materialFaceIndexCount

    const texturePath = textureIndex >= 0 && textureIndex < textures.length ? textures[textureIndex] : null
    const isOverlayLike = OVERLAY_PATTERN.test(localName) || OVERLAY_PATTERN.test(nameEn)
    if (OVERLAY_PATTERN.test(localName)) overlayNames.push(localName)
    else if (OVERLAY_PATTERN.test(nameEn)) overlayNames.push(nameEn)

    const doubleSidedVertices = uniqueVertexCount * 2
    materials.push({
      index: i,
      name: localName,
      nameEn,
      diffuse,
      alpha,
      drawFlags,
      isDoubleSided: (drawFlags & 0x01) !== 0,
      textureIndex,
      texturePath,
      faceIndexCount: materialFaceIndexCount,
      triangleCount: Math.floor(materialFaceIndexCount / 3),
      uniqueVertexCount,
      doubleSidedVertices,
      isTranslucent: alpha < 0.999 || TRANSLUCENT_PATTERN.test(localName) || TRANSLUCENT_PATTERN.test(nameEn),
      isOverlayLike,
      overLimitRisk: doubleSidedVertices > 65535,
    })
  }

  const boneCount = reader.i32()
  if (boneCount < 0) throw new Error('PMX 骨骼数为负')
  const bones = []
  for (let i = 0; i < boneCount; i += 1) {
    const localName = decodeText(reader, encoding)
    const nameEn = decodeText(reader, encoding)
    const position = [reader.f32(), reader.f32(), reader.f32()]
    const parentIndex = readSignedIndex(reader, boneIndexSize)
    reader.i32()
    const flags = reader.u16()
    reader.skip((flags & 0x0001) !== 0 ? boneIndexSize : 12)
    if ((flags & 0x0100) !== 0) reader.skip(boneIndexSize + 4)
    if ((flags & 0x0200) !== 0) reader.skip(boneIndexSize + 4)
    if ((flags & 0x0400) !== 0) reader.skip(12)
    if ((flags & 0x0800) !== 0) reader.skip(24)
    if ((flags & 0x2000) !== 0) reader.skip(4)
    if ((flags & 0x0020) !== 0) {
      reader.skip(boneIndexSize + 4 + 4)
      const linkCount = reader.i32()
      if (linkCount < 0) throw new Error('PMX IK 链接数为负')
      for (let link = 0; link < linkCount; link += 1) {
        reader.skip(boneIndexSize)
        const hasLimit = reader.u8()
        if (hasLimit !== 0) reader.skip(24)
      }
    }
    const stat = boneStats.get(i)
    bones.push({
      index: i,
      name: localName,
      nameEn,
      parentIndex,
      position,
      flags,
      isDeformable: (flags & 0x0002) !== 0 || (flags & 0x0004) !== 0,
      isIk: (flags & 0x0020) !== 0,
      isAppend: (flags & 0x0300) !== 0,
      vertexCount: stat ? stat.vertexCount : 0,
      totalWeight: stat ? stat.totalWeight : 0,
    })
  }

  const morphCount = reader.i32()
  if (morphCount < 0) throw new Error('PMX Morph 数为负')
  const morphs = []
  for (let i = 0; i < morphCount; i += 1) {
    const localName = decodeText(reader, encoding)
    decodeText(reader, encoding)
    reader.skip(1)
    const morphType = reader.u8()
    const offsetCount = reader.i32()
    if (offsetCount < 0) throw new Error('PMX Morph 偏移数为负')
    morphs.push(localName)
    for (let offset = 0; offset < offsetCount; offset += 1) {
      if (morphType === 0) reader.skip(morphIndexSize + 4)
      else if (morphType === 1) reader.skip(vertexIndexSize + 12)
      else if (morphType === 2) reader.skip(boneIndexSize + 12 + 16)
      else if (morphType >= 3 && morphType <= 7) reader.skip(vertexIndexSize + 16)
      else if (morphType === 8) reader.skip(materialIndexSize + 113)
      else if (morphType === 9) reader.skip(morphIndexSize + 4)
      else if (morphType === 10) reader.skip(rigidbodyIndexSize + 1 + 12 + 12)
      else throw new Error(`不支持的 PMX Morph 类型：${morphType}`)
    }
  }

  const weightedBoneCount = bones.filter((bone) => bone.vertexCount > 0).length
  const pose = detectPose(bones)

  return {
    version,
    encoding: encoding === 0 ? 'utf-16le' : 'utf-8',
    modelName,
    modelNameUniversal,
    comment: comment.slice(0, 240),
    vertexCount,
    faceIndexCount,
    triangleCount: Math.floor(faceIndexCount / 3),
    textureCount,
    materialCount,
    materialNames: materials.map((item) => item.name),
    boneCount,
    morphCount,
    morphNames: morphs,
    overlayLikeMaterials: [...new Set(overlayNames)],
    bounds,
    weights: {
      unweightedVertices,
      over4BonesVertices,
      weightTypeCounts,
      maxBonesPerVertex,
      weightedBoneCount,
    },
    textures,
    materials,
    bones,
    pose,
  }
}

export function parsePmxFile(filePath) {
  return parsePmxBuffer(fs.readFileSync(filePath))
}
