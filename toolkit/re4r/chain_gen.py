"""Pure-Python RE4R ``.chain.53`` generator / parser (MIT-compatible, independent implementation).

Implements the RE Engine chain v53 binary layout (magic ``chan``, little-endian, 16-byte
aligned sections, UTF-16LE NUL terminated strings, MMH3-32 wide bone-name hashes),
height-adaptive body / hair collision capsules, Tinsley-derived physics presets,
and automatic ring / open-row link planning for garment chains.

No Blender, no GPL code and no third-party packages are required.
"""
from __future__ import annotations

import math
import struct
from pathlib import Path

# --------------------------------------------------------------------------- constants
CHAIN_VERSION = 53
CHAIN_MAGIC = b"chan"
HEADER_BYTES = 112
CHAIN_SETTING_BYTES = 176
CHAIN_COLLISION_BYTES = 80
CHAIN_GROUP_BYTES = 120
CHAIN_NODE_BYTES = 80
CHAIN_LINK_BYTES = 32
CHAIN_LINK_NODE_BYTES = 8
ALIGN = 16

# Reference Tinsley hip height (metres) used by the body collider template.
REFERENCE_HIP_HEIGHT = 1.1254
REFERENCE_CHARACTER_HEIGHT = 1.75
MIN_COLLIDER_RADIUS = 0.035

SHAPE_SPHERE = 1
SHAPE_CAPSULE = 2
ANGLE_LIMIT_CONE = 1
# The long-skirt cage uses the existing inner-body collision layer.
INNER_BODY_COLLISION_LAYER = 4


# --------------------------------------------------------------------------- MurmurHash3 x86-32
def _rotl32(x: int, r: int) -> int:
    return ((x << r) | (x >> (32 - r))) & 0xFFFFFFFF


def murmur3_x86_32(key: bytes, seed: int = 0xFFFFFFFF) -> int:
    """MurmurHash3 (x86, 32-bit) over raw bytes, unsigned 32-bit result."""
    if isinstance(key, str):
        key = key.encode("utf-8")
    length = len(key)
    nblocks = length // 4
    h1 = seed & 0xFFFFFFFF
    c1, c2 = 0xCC9E2D51, 0x1B873593
    for bs in range(0, nblocks * 4, 4):
        k1 = key[bs] | (key[bs + 1] << 8) | (key[bs + 2] << 16) | (key[bs + 3] << 24)
        k1 = (_rotl32((c1 * k1) & 0xFFFFFFFF, 15) * c2) & 0xFFFFFFFF
        h1 ^= k1
        h1 = (_rotl32(h1, 13) * 5 + 0xE6546B64) & 0xFFFFFFFF
    ti = nblocks * 4
    tail = length & 3
    k1 = 0
    if tail >= 3:
        k1 ^= key[ti + 2] << 16
    if tail >= 2:
        k1 ^= key[ti + 1] << 8
    if tail >= 1:
        k1 ^= key[ti]
    if tail:
        k1 = (_rotl32((k1 * c1) & 0xFFFFFFFF, 15) * c2) & 0xFFFFFFFF
        h1 ^= k1
    h1 ^= length
    h1 ^= h1 >> 16
    h1 = (h1 * 0x85EBCA6B) & 0xFFFFFFFF
    h1 ^= h1 >> 13
    h1 = (h1 * 0xC2B2AE35) & 0xFFFFFFFF
    h1 ^= h1 >> 16
    return h1 & 0xFFFFFFFF


def hash_wide(name: str) -> int:
    """RE Engine wide string hash (NSACloud hash_wide): MMH3-32 of UTF-16LE-with-NUL-per-char.

    The reference implementation builds ``char + '\\x00'`` for every character and encodes
    UTF-8 (identical to UTF-16LE for ASCII bone names), seed 0xFFFFFFFF.
    """
    key = "".join(ch + "\x00" for ch in name).encode("utf-8")
    return murmur3_x86_32(key)


# --------------------------------------------------------------------------- binary helpers
def _u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def _i32(b, o):
    return struct.unpack_from("<i", b, o)[0]


def _u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]


def _f32(b, o):
    return struct.unpack_from("<f", b, o)[0]


def _i8(b, o):
    return struct.unpack_from("<b", b, o)[0]


def _f32s(b, o, n):
    return list(struct.unpack_from("<" + "f" * n, b, o))


def _align16(n):
    return (n + 15) & ~15


def _read_utf16z(b: bytes, o: int) -> str:
    e = o
    while b[e:e + 2] != b"\x00\x00":
        e += 2
    return b[o:e].decode("utf-16le", errors="replace")


def _utf16z(s: str) -> bytes:
    return s.encode("utf-16le") + b"\x00\x00"


# --------------------------------------------------------------------------- parse / write
_HEADER_DEFAULTS = dict(
    errFlags=0, masterSize=0,
    collisionAttrAssetOffset=0, extraDataOffset=0, ver53UnknOffset=0,
    chainWindSettingsCount=0, rotationOrder=0, defaultSettingIdx=0, calculateMode=1,
    chainAttrFlags=0, parameterFlag=0, calculateStepTime=2.0,
    modelCollisionSearch=0, legacyVersion=0,
)


def parse_chain_bytes(b: bytes) -> dict:
    """Parse a v53 chain file into a plain-dict document (mirrors analyze_re4r_mods.parse_chain)."""
    if len(b) < HEADER_BYTES:
        raise ValueError("chain file too short")
    ver = _u32(b, 0)
    magic = bytes(b[4:8])
    if magic != CHAIN_MAGIC:
        raise ValueError(f"not a chain file (magic={magic!r})")
    if ver != CHAIN_VERSION:
        raise ValueError(f"unsupported chain version {ver} (expected 53)")
    hd = dict(
        version=ver, magic=magic.decode("ascii"), errFlags=_u32(b, 8), masterSize=_u32(b, 12),
        collisionAttrAssetOffset=_u64(b, 16), chainModelCollisionOffset=_u64(b, 24),
        extraDataOffset=_u64(b, 32), chainGroupOffset=_u64(b, 40), chainLinkOffset=_u64(b, 48),
        ver53UnknOffset=_u64(b, 56), chainSettingsOffset=_u64(b, 64),
        chainWindSettingsOffset=_u64(b, 72),
        chainGroupCount=b[80], chainSettingsCount=b[81], chainModelCollisionCount=b[82],
        chainWindSettingsCount=b[83], chainLinkCount=b[84], rotationOrder=b[85],
        defaultSettingIdx=b[86], calculateMode=b[87], chainAttrFlags=_u32(b, 88),
        parameterFlag=_u32(b, 92), calculateStepTime=_f32(b, 96),
        modelCollisionSearch=b[100], legacyVersion=b[101], pad102=bytes(b[102:112]),
    )

    settings = []
    for i in range(hd["chainSettingsCount"]):
        o = hd["chainSettingsOffset"] + i * CHAIN_SETTING_BYTES
        s = dict(
            index=i, filterPathOffset=_u64(b, o), spray=_f32s(b, o + 8, 4), id=_u32(b, o + 24),
            chainType=b[o + 28], settingsAttrFlags=b[o + 29], muzzleDirection=b[o + 30],
            windID=_i8(b, o + 31), gravity=_f32s(b, o + 32, 3), muzzleVelocity=_f32s(b, o + 44, 3),
            damping=_f32(b, o + 56), secondDamping=_f32(b, o + 60),
            secondDampingSpeed=_f32(b, o + 64), minDamping=_f32(b, o + 68),
            secondMinDamping=_f32(b, o + 72), dampingPow=_f32(b, o + 76),
            secondDampingPow=_f32(b, o + 80), collideMaxVelocity=_f32(b, o + 84),
            springForce=_f32(b, o + 88), springLimitRate=_f32(b, o + 92),
            springMaxVelocity=_f32(b, o + 96), springCalcType=b[o + 100],
            windDelayType=b[o + 101], padding=_u16(b, o + 102), motionForce=_f32(b, o + 104),
            padding2=_f32(b, o + 108), reduceSelfDistanceRate=_f32(b, o + 112),
            secondReduceDistanceRate=_f32(b, o + 116), secondReduceDistanceSpeed=_f32(b, o + 120),
            friction=_f32(b, o + 124), shockAbsorptionRate=_f32(b, o + 128),
            coefOfElasticity=_f32(b, o + 132), coefOfExternalForces=_f32(b, o + 136),
            stretchInteractionRatio=_f32(b, o + 140), angleLimitInteractionRatio=_f32(b, o + 144),
            shootingElasticLimitRate=_f32(b, o + 148), groupDefaultAttr=_u32(b, o + 152),
            windEffectCoef=_f32(b, o + 156), velocityLimit=_f32(b, o + 160),
            hardness=_f32(b, o + 164), windDelaySpeed=_f32(b, o + 168),
            envWindEffectCoef=_f32(b, o + 172),
        )
        if s["filterPathOffset"]:
            s["filterPath"] = _read_utf16z(b, s["filterPathOffset"])
        settings.append(s)

    collisions = []
    for i in range(hd["chainModelCollisionCount"]):
        o = hd["chainModelCollisionOffset"] + i * CHAIN_COLLISION_BYTES
        collisions.append(dict(
            index=i, subDataOffset=_u64(b, o), pos=_f32s(b, o + 8, 3),
            pairPos=_f32s(b, o + 20, 3), rot=_f32s(b, o + 32, 4),
            rotationOrder=_u32(b, o + 48), jointNameHash=_u32(b, o + 52),
            pairJointNameHash=_u32(b, o + 56), radius=_f32(b, o + 60),
            endRadius=_f32(b, o + 64), lerp=_f32(b, o + 68), shape=b[o + 72],
            div=b[o + 73], subDataCount=_u16(b, o + 74),
            collisionFilterFlags=_i32(b, o + 76),
        ))

    def read_node(no):
        return dict(
            angleDir=_f32s(b, no, 4), angleLimitRad=_f32(b, no + 16),
            angleLimitDistance=_f32(b, no + 20), angleLimitRestitution=_f32(b, no + 24),
            angleLimitRestituteStopSpeed=_f32(b, no + 28), collisionRadius=_f32(b, no + 32),
            collisionFilterFlags=_i32(b, no + 36), capsuleStretchRate0=_f32(b, no + 40),
            capsuleStretchRate1=_f32(b, no + 44), attrFlags=_u32(b, no + 48),
            constraintJntNameHash=_u32(b, no + 52), windCoef=_f32(b, no + 56),
            angleMode=b[no + 60], collisionShape=b[no + 61], attachType=b[no + 62],
            rotationType=b[no + 63], jiggleDataOffset=_u64(b, no + 64),
            gravityCoef=_f32(b, no + 72), padding=_u32(b, no + 76),
        )

    groups = []
    for i in range(hd["chainGroupCount"]):
        o = hd["chainGroupOffset"] + i * CHAIN_GROUP_BYTES
        g = dict(
            index=i, termOffset=_u64(b, o), nodeOffset=_u64(b, o + 8),
            settingID=_i32(b, o + 16), nodeCount=b[o + 20], rotationOrder=b[o + 21],
            autoBlendCheckNodeNo=b[o + 22], windID=_i8(b, o + 23),
            terminateNodeNameHash=_u32(b, o + 24), attrFlags=_i32(b, o + 28),
            collisionFilterFlags=_i32(b, o + 32),
            extraNodeLocalPos=_f32s(b, o + 36, 3),
            tag0=_i32(b, o + 48), tag1=_i32(b, o + 52), tag2=_i32(b, o + 56), tag3=_i32(b, o + 60),
            reserved64=bytes(b[o + 64:o + 80]),
            dampingNoise0=_f32(b, o + 80), dampingNoise1=_f32(b, o + 84),
            endRotConstMax=_f32(b, o + 88), reserved92=bytes(b[o + 92:o + 94]),
            subGroupCount=_u16(b, o + 94), colliderQualityLevel=_u32(b, o + 96),
            reserved100=bytes(b[o + 100:o + 104]),
            clspFlags0=_i32(b, o + 104), clspFlags1=_i32(b, o + 108),
            subGroupDataOffset=_u64(b, o + 112),
        )
        g["terminateNodeName"] = _read_utf16z(b, g["termOffset"]) if g["termOffset"] else ""
        g["nodes"] = [read_node(g["nodeOffset"] + j * CHAIN_NODE_BYTES) for j in range(g["nodeCount"])]
        g["subGroups"] = []
        for sg in range(g["subGroupCount"]):
            so = g["subGroupDataOffset"] + sg * 16
            no = _u64(b, so)
            g["subGroups"].append(dict(subGroupID=_i32(b, so + 8), settingID=_i32(b, so + 12),
                                       nodeOffset=no,
                                       nodes=[read_node(no + j * CHAIN_NODE_BYTES) for j in range(g["nodeCount"])]))
        groups.append(g)

    links = []
    for i in range(hd["chainLinkCount"]):
        o = hd["chainLinkOffset"] + i * CHAIN_LINK_BYTES
        l = dict(
            index=i, nodeOffset=_u64(b, o), hashA=_u32(b, o + 8), hashB=_u32(b, o + 12),
            distanceShrinkLimitCoef=_f32(b, o + 16), distanceExpandLimitCoef=_f32(b, o + 20),
            linkMode=b[o + 24], connectFlags=b[o + 25], linkAttrFlags=_u16(b, o + 26),
            nodeCount=b[o + 28], skipGroupA=b[o + 29], skipGroupB=b[o + 30], linkOrder=b[o + 31],
        )
        if l["nodeOffset"] and l["nodeCount"]:
            l["nodes"] = [dict(collisionRadius=_f32(b, l["nodeOffset"] + j * 8),
                               collisionFilterFlags=_i32(b, l["nodeOffset"] + j * 8 + 4))
                          for j in range(l["nodeCount"])]
        else:
            l["nodes"] = []
        links.append(l)
    return dict(header=hd, settings=settings, collisions=collisions, groups=groups, links=links)


def parse_chain_file(path) -> dict:
    return parse_chain_bytes(Path(path).read_bytes())


def _pack_setting(s: dict) -> bytes:
    o = bytearray(CHAIN_SETTING_BYTES)
    struct.pack_into("<Q", o, 0, int(s.get("filterPathOffset", 0)))
    struct.pack_into("<4f", o, 8, *[float(x) for x in s.get("spray", [0, 0, 0, 0])])
    struct.pack_into("<I", o, 24, int(s.get("id", 0)))
    o[28] = int(s.get("chainType", 0)) & 0xFF
    o[29] = int(s.get("settingsAttrFlags", 1)) & 0xFF
    o[30] = int(s.get("muzzleDirection", 1)) & 0xFF
    struct.pack_into("<b", o, 31, int(s.get("windID", 0)))
    struct.pack_into("<3f", o, 32, *[float(x) for x in s.get("gravity", [0, -5, 0])])
    struct.pack_into("<3f", o, 44, *[float(x) for x in s.get("muzzleVelocity", [0, 0, 0])])
    for off, key, default in [
        (56, "damping", 0.3), (60, "secondDamping", 0.05), (64, "secondDampingSpeed", 0.0),
        (68, "minDamping", 0.185), (72, "secondMinDamping", 0.05), (76, "dampingPow", 1.0),
        (80, "secondDampingPow", 1.0), (84, "collideMaxVelocity", 0.0), (88, "springForce", 0.0),
        (92, "springLimitRate", 0.0), (96, "springMaxVelocity", 0.0), (104, "motionForce", 0.0),
        (108, "padding2", 0.0), (112, "reduceSelfDistanceRate", 0.0),
        (116, "secondReduceDistanceRate", 0.0), (120, "secondReduceDistanceSpeed", 0.0),
        (124, "friction", 0.0), (128, "shockAbsorptionRate", 0.0), (132, "coefOfElasticity", 0.0),
        (136, "coefOfExternalForces", 0.0), (140, "stretchInteractionRatio", 0.0),
        (144, "angleLimitInteractionRatio", 0.0), (148, "shootingElasticLimitRate", 0.0),
        (156, "windEffectCoef", 0.0), (160, "velocityLimit", 0.0), (164, "hardness", 0.0),
        (168, "windDelaySpeed", 0.0), (172, "envWindEffectCoef", 0.0),
    ]:
        struct.pack_into("<f", o, off, float(s.get(key, default)))
    o[100] = int(s.get("springCalcType", 0)) & 0xFF
    o[101] = int(s.get("windDelayType", 0)) & 0xFF
    struct.pack_into("<H", o, 102, int(s.get("padding", 0)))
    struct.pack_into("<I", o, 152, int(s.get("groupDefaultAttr", 0)))
    return bytes(o)


def _pack_collision(c: dict) -> bytes:
    o = bytearray(CHAIN_COLLISION_BYTES)
    struct.pack_into("<Q", o, 0, int(c.get("subDataOffset", 0)))
    struct.pack_into("<3f", o, 8, *[float(x) for x in c["pos"]])
    struct.pack_into("<3f", o, 20, *[float(x) for x in c["pairPos"]])
    struct.pack_into("<4f", o, 32, *[float(x) for x in c.get("rot", [0, 0, 0, 1])])
    struct.pack_into("<I", o, 48, int(c.get("rotationOrder", 0)))
    struct.pack_into("<I", o, 52, int(c["jointNameHash"]) & 0xFFFFFFFF)
    struct.pack_into("<I", o, 56, int(c["pairJointNameHash"]) & 0xFFFFFFFF)
    struct.pack_into("<f", o, 60, float(c["radius"]))
    struct.pack_into("<f", o, 64, float(c.get("endRadius", c["radius"])))
    struct.pack_into("<f", o, 68, float(c.get("lerp", 0.0)))
    o[72] = int(c.get("shape", SHAPE_CAPSULE)) & 0xFF
    o[73] = int(c.get("div", 0)) & 0xFF
    struct.pack_into("<H", o, 74, int(c.get("subDataCount", 0)))
    struct.pack_into("<i", o, 76, int(c.get("collisionFilterFlags", 0)))
    return bytes(o)


def _pack_node(n: dict) -> bytes:
    o = bytearray(CHAIN_NODE_BYTES)
    ad = n.get("angleDir") or [0.0, 0.0, 0.0, 1.0]
    struct.pack_into("<4f", o, 0, *[float(x) for x in ad])
    struct.pack_into("<f", o, 16, float(n.get("angleLimitRad", 0.0)))
    struct.pack_into("<f", o, 20, float(n.get("angleLimitDistance", 0.0)))
    struct.pack_into("<f", o, 24, float(n.get("angleLimitRestitution", 0.0)))
    struct.pack_into("<f", o, 28, float(n.get("angleLimitRestituteStopSpeed", 0.1)))
    struct.pack_into("<f", o, 32, float(n.get("collisionRadius", 0.0)))
    struct.pack_into("<i", o, 36, int(n.get("collisionFilterFlags", 0)))
    struct.pack_into("<f", o, 40, float(n.get("capsuleStretchRate0", 1.0)))
    struct.pack_into("<f", o, 44, float(n.get("capsuleStretchRate1", 1.0)))
    struct.pack_into("<I", o, 48, int(n.get("attrFlags", 0)) & 0xFFFFFFFF)
    struct.pack_into("<I", o, 52, int(n.get("constraintJntNameHash", 0)) & 0xFFFFFFFF)
    struct.pack_into("<f", o, 56, float(n.get("windCoef", 0.0)))
    o[60] = int(n.get("angleMode", ANGLE_LIMIT_CONE)) & 0xFF
    o[61] = int(n.get("collisionShape", SHAPE_SPHERE)) & 0xFF
    o[62] = int(n.get("attachType", 0)) & 0xFF
    o[63] = int(n.get("rotationType", 0)) & 0xFF
    struct.pack_into("<Q", o, 64, int(n.get("jiggleDataOffset", 0)))
    struct.pack_into("<f", o, 72, float(n.get("gravityCoef", 1.0)))
    struct.pack_into("<I", o, 76, int(n.get("padding", 0)) & 0xFFFFFFFF)
    return bytes(o)


def write_chain_bytes(doc: dict) -> bytes:
    """Serialize a chain document (same structure as parse_chain_bytes output) to v53 bytes."""
    hd_in = doc.get("header", {})
    settings_in = list(doc.get("settings", []))
    collisions_in = list(doc.get("collisions", []))
    groups_in = list(doc.get("groups", []))
    links_in = list(doc.get("links", []))
    for i, s in enumerate(settings_in):
        s = dict(s); s.setdefault("id", i)
    if len(settings_in) > 255 or len(collisions_in) > 255 or len(groups_in) > 255 or len(links_in) > 255:
        raise ValueError("chain section count exceeds uint8 limit")
    out = bytearray(HEADER_BYTES)
    settings_off = len(out)
    for s in settings_in:
        out.extend(_pack_setting(s))
    collision_off = len(out)
    for c in collisions_in:
        out.extend(_pack_collision(c))
    group_off = len(out)
    out.extend(b"\x00" * (CHAIN_GROUP_BYTES * len(groups_in)))
    if len(out) % ALIGN:
        out.extend(b"\x00" * (ALIGN - (len(out) % ALIGN)))

    for gi, g in enumerate(groups_in):
        term = g.get("terminateNodeName", "")
        nodes = list(g.get("nodes", []))
        if not nodes:
            raise ValueError(f"group {gi} has no nodes")
        if len(nodes) > 255:
            raise ValueError("group nodeCount exceeds uint8")
        term_off = len(out)
        out.extend(_utf16z(term))
        if len(out) % ALIGN:
            out.extend(b"\x00" * (ALIGN - (len(out) % ALIGN)))
        node_off = len(out)
        for n in nodes:
            out.extend(_pack_node(n))
        sub_off = len(out)
        if g.get("subGroupCount", 0):
            raise ValueError("subgroup serialization is not supported by the generator")
        go = group_off + gi * CHAIN_GROUP_BYTES
        struct.pack_into("<Q", out, go, term_off)
        struct.pack_into("<Q", out, go + 8, node_off)
        struct.pack_into("<i", out, go + 16, int(g.get("settingID", 0)))
        out[go + 20] = len(nodes)
        out[go + 21] = int(g.get("rotationOrder", 0)) & 0xFF
        out[go + 22] = int(g.get("autoBlendCheckNodeNo", 0)) & 0xFF
        struct.pack_into("<b", out, go + 23, int(g.get("windID", 0)))
        struct.pack_into("<I", out, go + 24, hash_wide(term) & 0xFFFFFFFF)
        struct.pack_into("<i", out, go + 28, int(g.get("attrFlags", 33971)))
        struct.pack_into("<i", out, go + 32, int(g.get("collisionFilterFlags", 0)))
        struct.pack_into("<3f", out, go + 36, *[float(x) for x in g.get("extraNodeLocalPos", [0, 0, 0])])
        for k in range(4):
            struct.pack_into("<i", out, go + 48 + 4 * k, int(g.get(f"tag{k}", 0)))
        out[go + 64:go + 80] = bytes(g.get("reserved64", b"\x00" * 16))[:16].ljust(16, b"\x00")
        struct.pack_into("<f", out, go + 80, float(g.get("dampingNoise0", 0.0)))
        struct.pack_into("<f", out, go + 84, float(g.get("dampingNoise1", 0.0)))
        struct.pack_into("<f", out, go + 88, float(g.get("endRotConstMax", 12.5)))
        out[go + 92:go + 94] = bytes(g.get("reserved92", b"\x00\x00"))[:2].ljust(2, b"\x00")
        struct.pack_into("<H", out, go + 94, int(g.get("subGroupCount", 0)))
        struct.pack_into("<I", out, go + 96, int(g.get("colliderQualityLevel", 0)))
        out[go + 100:go + 104] = bytes(g.get("reserved100", b"\x00" * 4))[:4].ljust(4, b"\x00")
        struct.pack_into("<i", out, go + 104, int(g.get("clspFlags0", -1)))
        struct.pack_into("<i", out, go + 108, int(g.get("clspFlags1", -1)))
        struct.pack_into("<Q", out, go + 112, sub_off)

    link_off = len(out)
    link_node_offsets = []
    if links_in:
        link_struct_start = len(out)
        out.extend(b"\x00" * (CHAIN_LINK_BYTES * len(links_in)))
        cursor = link_struct_start + CHAIN_LINK_BYTES * len(links_in)
        for li, l in enumerate(links_in):
            lnodes = list(l.get("nodes", []))
            if lnodes:
                link_node_offsets.append(cursor)
                for ln in lnodes:
                    out.extend(struct.pack("<fi", float(ln["collisionRadius"]), int(ln["collisionFilterFlags"])))
                cursor += CHAIN_LINK_NODE_BYTES * len(lnodes)
            else:
                link_node_offsets.append(0)
        for li, l in enumerate(links_in):
            lo = link_struct_start + li * CHAIN_LINK_BYTES
            lnodes = list(l.get("nodes", []))
            struct.pack_into("<Q", out, lo, link_node_offsets[li])
            struct.pack_into("<I", out, lo + 8, int(l.get("hashA", 0)) & 0xFFFFFFFF)
            struct.pack_into("<I", out, lo + 12, int(l.get("hashB", 0)) & 0xFFFFFFFF)
            struct.pack_into("<f", out, lo + 16, float(l.get("distanceShrinkLimitCoef", 0.0)))
            struct.pack_into("<f", out, lo + 20, float(l.get("distanceExpandLimitCoef", 0.0)))
            out[lo + 24] = int(l.get("linkMode", 0)) & 0xFF
            out[lo + 25] = int(l.get("connectFlags", 1)) & 0xFF
            struct.pack_into("<H", out, lo + 26, int(l.get("linkAttrFlags", 1)))
            out[lo + 28] = len(lnodes)
            out[lo + 29] = int(l.get("skipGroupA", 0)) & 0xFF
            out[lo + 30] = int(l.get("skipGroupB", 0)) & 0xFF
            out[lo + 31] = int(l.get("linkOrder", 0)) & 0xFF
    if len(out) % ALIGN:
        out.extend(b"\x00" * (ALIGN - (len(out) % ALIGN)))

    # header
    struct.pack_into("<I", out, 0, CHAIN_VERSION)
    out[4:8] = CHAIN_MAGIC
    struct.pack_into("<I", out, 8, int(hd_in.get("errFlags", 0)))
    struct.pack_into("<I", out, 12, int(hd_in.get("masterSize", 0)))
    struct.pack_into("<Q", out, 16, int(hd_in.get("collisionAttrAssetOffset", 0)))
    struct.pack_into("<Q", out, 24, collision_off)
    struct.pack_into("<Q", out, 32, int(hd_in.get("extraDataOffset", 0)))
    struct.pack_into("<Q", out, 40, group_off)
    struct.pack_into("<Q", out, 48, link_off)
    struct.pack_into("<Q", out, 56, int(hd_in.get("ver53UnknOffset", 0)))
    struct.pack_into("<Q", out, 64, settings_off)
    struct.pack_into("<Q", out, 72, link_off)
    out[80] = len(groups_in)
    out[81] = len(settings_in)
    out[82] = len(collisions_in)
    out[83] = 0  # generated files emit no wind settings section
    out[84] = len(links_in)
    out[85] = int(hd_in.get("rotationOrder", 0)) & 0xFF
    out[86] = int(hd_in.get("defaultSettingIdx", 0)) & 0xFF
    out[87] = int(hd_in.get("calculateMode", 1)) & 0xFF
    struct.pack_into("<I", out, 88, int(hd_in.get("chainAttrFlags", 0)))
    struct.pack_into("<I", out, 92, int(hd_in.get("parameterFlag", 0)))
    struct.pack_into("<f", out, 96, float(hd_in.get("calculateStepTime", 2.0)))
    out[100] = int(hd_in.get("modelCollisionSearch", 0)) & 0xFF
    out[101] = int(hd_in.get("legacyVersion", 0)) & 0xFF
    pad = bytes(hd_in.get("pad102", b"\x00" * 10))[:10].ljust(10, b"\x00")
    out[102:112] = pad
    return bytes(out)


def write_chain_file(path, doc: dict) -> dict:
    data = write_chain_bytes(doc)
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return dict(path=str(p), bytes=len(data), sha256=__import__("hashlib").sha256(data).hexdigest())


def chain_doc_summary(doc: dict) -> dict:
    hd = doc["header"]
    return dict(
        version=hd["version"], groups=len(doc["groups"]), settings=len(doc["settings"]),
        collisions=len(doc["collisions"]), links=len(doc["links"]),
        groupNames=[g["terminateNodeName"] for g in doc["groups"]],
        nodeCounts=[g["nodeCount"] for g in doc["groups"]],
        settingGravities={str(s["id"]): s["gravity"] for s in doc["settings"]},
    )


# --------------------------------------------------------------------------- collider templates
# 18 body capsules from Tinsley cha000_00.chain.53 (slots 0..17 in original order).
BODY_COLLIDER_TEMPLATE = [
    dict(joint="L_Shin", pairJoint="L_Foot", shape=2, radius=0.05, filter=4, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="L_Foot", pairJoint="L_Toe", shape=2, radius=0.04442, filter=4, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="Hip", pairJoint="L_Thigh", shape=2, radius=0.065, filter=4, pos=[0.0, 0.012, -0.023], pairPos=[-0.015, 0.034934, -0.009251]),
    dict(joint="L_Thigh", pairJoint="L_Shin", shape=2, radius=0.077, filter=4, pos=[-0.012, 0.009957, -0.006072], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="R_Shin", pairJoint="R_Foot", shape=2, radius=0.05, filter=4, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="R_Foot", pairJoint="R_Toe", shape=2, radius=0.04442, filter=4, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="Hip", pairJoint="R_Thigh", shape=2, radius=0.065, filter=4, pos=[0.0, 0.012, -0.023], pairPos=[0.015, 0.034934, -0.009251]),
    dict(joint="R_Thigh", pairJoint="R_Shin", shape=2, radius=0.077, filter=4, pos=[0.012, 0.009957, -0.006072], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="Spine_1", pairJoint="Spine_1", shape=2, radius=0.052, filter=8, pos=[-0.113, 0.049875, -0.099778], pairPos=[0.113, 0.049875, -0.099778]),
    dict(joint="Hip", pairJoint="Hip", shape=2, radius=0.065, filter=8, pos=[-0.121, -0.01341, -0.138956], pairPos=[0.121, -0.01341, -0.138956]),
    dict(joint="Hip", pairJoint="Hip", shape=2, radius=0.071, filter=8, pos=[-0.126, -0.10841, -0.156956], pairPos=[0.126, -0.10841, -0.156956]),
    dict(joint="Hip", pairJoint="Hip", shape=2, radius=0.076, filter=8, pos=[-0.131, -0.20541, -0.172956], pairPos=[0.131, -0.20541, -0.172956]),
    dict(joint="Hip", pairJoint="Hip", shape=2, radius=0.08, filter=8, pos=[-0.14, -0.30941, -0.185956], pairPos=[0.14, -0.30941, -0.185956]),
    dict(joint="Hip", pairJoint="Hip", shape=2, radius=0.082, filter=8, pos=[-0.153, -0.41141, -0.198956], pairPos=[0.153, -0.41141, -0.198956]),
    dict(joint="L_Thigh", pairJoint="L_Shin", shape=2, radius=0.087, filter=8, pos=[-0.003158, -0.013717, -0.031033], pairPos=[0.000416, 0.000445, 0.000021]),
    dict(joint="L_Shin", pairJoint="L_Foot", shape=2, radius=0.106, filter=8, pos=[0.000416, 0.000445, 0.000021], pairPos=[0.000268, 0.000391, -0.009495]),
    dict(joint="R_Thigh", pairJoint="R_Shin", shape=2, radius=0.087, filter=8, pos=[0.003158, -0.013718, -0.031033], pairPos=[-0.000416, 0.000445, 0.000022]),
    dict(joint="R_Shin", pairJoint="R_Foot", shape=2, radius=0.106, filter=8, pos=[-0.000416, 0.000445, 0.000022], pairPos=[-0.000268, 0.00039, -0.009494]),
]

# 24 hair / upper-body capsules from Tinsley cha000_20.chain.53.
HAIR_COLLIDER_TEMPLATE = [
    dict(joint="L_Forearm", pairJoint="L_Hand", shape=2, radius=0.044, filter=48, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="L_Shoulder", pairJoint="L_UpperArm", shape=2, radius=0.047, filter=48, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="L_UpperArm", pairJoint="L_Forearm", shape=2, radius=0.051, filter=48, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="R_Forearm", pairJoint="R_Hand", shape=2, radius=0.044, filter=48, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="R_Shoulder", pairJoint="R_UpperArm", shape=2, radius=0.047, filter=48, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="R_UpperArm", pairJoint="R_Forearm", shape=2, radius=0.051, filter=48, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="Spine_1", pairJoint="Spine_2", shape=2, radius=0.098, filter=48, pos=[0.0, 0.002988, -0.024821], pairPos=[0.0, 0.08719, -0.014105]),
    dict(joint="Head", pairJoint="Head", shape=2, radius=0.045, filter=48, pos=[0.0, -0.028164, 0.045197], pairPos=[0.0, 0.101561, 0.035851]),
    dict(joint="Head", pairJoint="Head", shape=2, radius=0.057147, filter=48, pos=[0.0, 0.05413, -0.022246], pairPos=[0.0, 0.141057, -0.025826]),
    dict(joint="Neck_1", pairJoint="Head", shape=2, radius=0.044, filter=48, pos=[0.0, -0.017856, 0.002269], pairPos=[0.0, -0.015399, -0.009374]),
    dict(joint="Spine_2", pairJoint="Spine_2", shape=2, radius=0.058, filter=16, pos=[0.0, 0.118, -0.077], pairPos=[0.0, 0.219, -0.073]),
    dict(joint="Spine_2", pairJoint="Spine_2", shape=2, radius=0.043, filter=16, pos=[-0.078, 0.263212, -0.095017], pairPos=[0.078, 0.263212, -0.095017]),
    dict(joint="Spine_2", pairJoint="Spine_2", shape=2, radius=0.041, filter=16, pos=[-0.066, 0.179344, -0.109721], pairPos=[0.066, 0.179344, -0.109721]),
    dict(joint="Spine_2", pairJoint="Spine_2", shape=2, radius=0.044, filter=32, pos=[-0.067, 0.126401, 0.061341], pairPos=[0.067, 0.126401, 0.061341]),
    dict(joint="R_Thigh", pairJoint="R_Shin", shape=2, radius=0.091, filter=48, pos=[0.011158, -0.019523, -0.003991], pairPos=[-0.000416, 0.000445, 0.000022]),
    dict(joint="R_Hand", pairJoint="R_MiddleF2", shape=2, radius=0.042, filter=48, pos=[-0.009896, 0.001101, 0.001832], pairPos=[-0.002106, -0.000871, 0.000864]),
    dict(joint="Spine_2", pairJoint="R_Shoulder", shape=2, radius=0.05, filter=32, pos=[-0.034, 0.223293, 0.024195], pairPos=[-0.102926, -0.01489, -0.0021]),
    dict(joint="Spine_2", pairJoint="R_Shoulder", shape=2, radius=0.045, filter=16, pos=[-0.073, 0.253969, -0.049778], pairPos=[-0.113926, -0.01189, -0.0641]),
    dict(joint="L_Thigh", pairJoint="L_Shin", shape=2, radius=0.091, filter=48, pos=[-0.011158, -0.019523, -0.003991], pairPos=[0.000416, 0.000445, 0.000021]),
    dict(joint="L_Hand", pairJoint="L_MiddleF2", shape=2, radius=0.042, filter=48, pos=[0.009896, 0.001102, 0.001833], pairPos=[0.002106, -0.000869, 0.000864]),
    dict(joint="Spine_2", pairJoint="L_Shoulder", shape=2, radius=0.05, filter=32, pos=[0.034, 0.223293, 0.024195], pairPos=[0.102926, -0.01489, -0.0021]),
    dict(joint="Spine_2", pairJoint="L_Shoulder", shape=2, radius=0.045, filter=16, pos=[0.073, 0.253969, -0.049778], pairPos=[0.113926, -0.01189, -0.0641]),
    dict(joint="L_UpperArm", pairJoint="L_UpperArm", shape=2, radius=0.061, filter=48, pos=[0.100891, 0.1184, -0.027261], pairPos=[0.075891, 0.1754, -0.008261]),
    dict(joint="Spine_2", pairJoint="Spine_2", shape=2, radius=0.036, filter=16, pos=[-0.078, 0.292327, -0.08562], pairPos=[0.078, 0.292327, -0.08562]),
]


# Full-leg and hip coverage for long skirts. Keep the thigh radius below the
# shin/waist clearance limit so the first movable skirt nodes can settle at rest.
LONG_SKIRT_COLLIDER_TEMPLATE = [
    dict(joint="L_Thigh", pairJoint="L_Shin", shape=2, radius=0.100, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="R_Thigh", pairJoint="R_Shin", shape=2, radius=0.100, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="L_Shin", pairJoint="L_Foot", shape=2, radius=0.100, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="R_Shin", pairJoint="R_Foot", shape=2, radius=0.100, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="L_Foot", pairJoint="L_Toe", shape=2, radius=0.085, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="R_Foot", pairJoint="R_Toe", shape=2, radius=0.085, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="Spine_0", pairJoint="L_Thigh", shape=2, radius=0.105, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="Spine_0", pairJoint="R_Thigh", shape=2, radius=0.105, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="L_Thigh", pairJoint="R_Thigh", shape=2, radius=0.105, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="Hip", pairJoint="Hip", shape=2, radius=0.095, filter=-1, pos=[-0.10, -0.05, -0.04], pairPos=[0.10, -0.05, -0.04]),
    dict(joint="Hip", pairJoint="Spine_1", shape=2, radius=0.098, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="Spine_1", pairJoint="Spine_2", shape=2, radius=0.105, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
]

# 6-capsule minimal leg/hip collider core shared across Chaos / Repi (filter=-1).
MINIMAL_BODY_COLLIDER_TEMPLATE = [
    dict(joint="L_Shin", pairJoint="L_Foot", shape=2, radius=0.05, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="L_Thigh", pairJoint="L_Shin", shape=2, radius=0.07, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="Spine_0", pairJoint="L_Thigh", shape=2, radius=0.045, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="R_Shin", pairJoint="R_Foot", shape=2, radius=0.05, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="R_Thigh", pairJoint="R_Shin", shape=2, radius=0.07, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
    dict(joint="Spine_0", pairJoint="R_Thigh", shape=2, radius=0.045, filter=-1, pos=[0.0, 0.0, 0.0], pairPos=[0.0, 0.0, 0.0]),
]


def collider_scale_for_height(target_hip_height: float) -> float:
    if target_hip_height <= 0:
        raise ValueError("target_hip_height must be positive")
    return float(target_hip_height) / REFERENCE_HIP_HEIGHT


def scale_collider_template(template, scale: float, min_radius: float = MIN_COLLIDER_RADIUS):
    """Scale capsule offsets and radii; radii are clamped to >= min_radius."""
    out = []
    for i, c in enumerate(template):
        r = max(float(min_radius), float(c["radius"]) * scale)
        rec = dict(
            index=i, subDataOffset=0,
            pos=[float(x) * scale for x in c["pos"]],
            pairPos=[float(x) * scale for x in c["pairPos"]],
            rot=[0.0, 0.0, 0.0, 1.0], rotationOrder=0,
            joint=c["joint"], pairJoint=c["pairJoint"],
            jointNameHash=hash_wide(c["joint"]),
            pairJointNameHash=hash_wide(c["pairJoint"]),
            radius=r, endRadius=r, lerp=0.0, shape=int(c.get("shape", SHAPE_CAPSULE)),
            div=0, subDataCount=0, collisionFilterFlags=int(c["filter"]),
        )
        out.append(rec)
    return out


def build_body_colliders(target_hip_height: float, tier: str = "layered"):
    """Build height-scaled body collision capsules.

    ``tier="layered"`` (default) uses Tinsley's 18-capsule layered cage (filter 4 inner +
    filter 8 outer skirt/drape). ``tier="long_skirt"`` uses a full-leg and hip cage
    on the inner-body layer. ``tier="minimal"`` uses
    the 6-capsule leg/hip core shared across Chaos/Repi when no layered linked garments
    are present.
    """
    scale = collider_scale_for_height(target_hip_height)
    if tier == "layered":
        tpl = BODY_COLLIDER_TEMPLATE
    elif tier == "long_skirt":
        tpl = [dict(c, filter=INNER_BODY_COLLISION_LAYER) for c in LONG_SKIRT_COLLIDER_TEMPLATE]
    elif tier == "minimal":
        tpl = MINIMAL_BODY_COLLIDER_TEMPLATE
    else:
        raise ValueError(f"unknown body collider tier {tier!r}")
    return scale_collider_template(tpl, scale, MIN_COLLIDER_RADIUS)


def build_hair_colliders(target_hip_height: float, available_bones=None):
    scale = collider_scale_for_height(target_hip_height)
    if available_bones is None:
        return scale_collider_template(HAIR_COLLIDER_TEMPLATE, scale, MIN_COLLIDER_RADIUS)
    avail = set(available_bones)
    adapted = []
    for c in HAIR_COLLIDER_TEMPLATE:
        joint = c["joint"]
        pair = c["pairJoint"]
        if joint not in avail:
            continue
        if pair not in avail:
            # e.g. cha000_20 hair skeleton has L_Hand/R_Hand but omits finger bones (L_MiddleF2/R_MiddleF2).
            # Anchor the hand capsule cleanly on joint alone instead of polluting hair mesh with body bones.
            sign = 1.0 if joint.startswith("L_") else (-1.0 if joint.startswith("R_") else 0.0)
            c = dict(c, pairJoint=joint, pairPos=[c["pos"][0] + sign * 0.08, c["pos"][1], c["pos"][2]])
        adapted.append(c)
    return scale_collider_template(adapted, scale, MIN_COLLIDER_RADIUS)


# --------------------------------------------------------------------------- physics presets
def _setting(gravity_y, damping, min_damping, spring_force, spring_max_v, velocity_limit,
             collide_max_v=None, env_wind=0.0, second_damping=0.05, second_min_damping=0.05,
             stretch_interaction=0.0, angle_limit_interaction=0.0):
    return dict(
        gravity=[0.0, float(gravity_y), 0.0], damping=float(damping),
        secondDamping=float(second_damping), secondDampingSpeed=0.0,
        minDamping=float(min_damping), secondMinDamping=float(second_min_damping),
        dampingPow=1.0, secondDampingPow=1.0,
        collideMaxVelocity=float(spring_max_v if collide_max_v is None else collide_max_v),
        springForce=float(spring_force), springLimitRate=0.0, springMaxVelocity=float(spring_max_v),
        springCalcType=0, windDelayType=0, motionForce=0.0, padding2=0.0,
        reduceSelfDistanceRate=0.0, secondReduceDistanceRate=0.0, secondReduceDistanceSpeed=0.0,
        friction=0.0, shockAbsorptionRate=0.0, coefOfElasticity=0.0, coefOfExternalForces=0.0,
        stretchInteractionRatio=float(stretch_interaction),
        angleLimitInteractionRatio=float(angle_limit_interaction),
        shootingElasticLimitRate=0.0,
        groupDefaultAttr=0, windEffectCoef=0.0, velocityLimit=float(velocity_limit),
        hardness=0.0, windDelaySpeed=0.0, envWindEffectCoef=float(env_wind),
        chainType=0, settingsAttrFlags=1, muzzleDirection=1, windID=0,
        spray=[0.0, 0.0, 0.0, 0.0], muzzleVelocity=[0.0, 0.0, 0.0],
    )


PRESETS = {
    # Hair gravities follow the requested preset order: short -5.8 / mid -5.4 / long -4.7.
    # Wider angle limits (10..46 deg) + lighter damping keep anime hair lively instead of helmet-stiff.
    "hair_short": dict(
        kind="hair", mesh="hair", windCoef=0.0, collisionFilterFlags=16, collisionShape=SHAPE_SPHERE,
        settings=_setting(-5.8, 0.24, 0.16, 0.025, 1.9, 1.9, 1.9, 0.0),
        nodePattern=dict(nodeCount=3, angleLimitRad=[0.1745, 0.3142, 0.4887],
                         collisionRadius=[0.0, 0.003, 0.005]),
    ),
    "hair_mid": dict(
        kind="hair", mesh="hair", windCoef=0.0, collisionFilterFlags=16, collisionShape=SHAPE_SPHERE,
        settings=_setting(-5.4, 0.21, 0.14, 0.018, 2.3, 2.3, 2.3, 0.0),
        nodePattern=dict(nodeCount=4, angleLimitRad=[0.1745, 0.3491, 0.5236, 0.6632],
                         collisionRadius=[0.0, 0.004, 0.008, 0.009]),
    ),
    "hair_long": dict(
        kind="hair", mesh="hair", windCoef=0.0, collisionFilterFlags=16, collisionShape=SHAPE_SPHERE,
        settings=_setting(-4.7, 0.19, 0.13, 0.015, 2.8, 2.8, 2.8, 0.0),
        nodePattern=dict(nodeCount=6, angleLimitRad=[0.1745, 0.2967, 0.4363, 0.5760, 0.6981, 0.8029],
                         collisionRadius=[0.0, 0.0031, 0.0058, 0.008, 0.0095, 0.0101]),
    ),
    "skirt": dict(
        kind="skirt", mesh="body", windCoef=1.0, collisionFilterFlags=4, collisionShape=SHAPE_CAPSULE,
        settings=_setting(-9.5, 0.24, 0.168, 0.009, 2.85, 2.85, 2.85, 0.01),
        nodePattern=dict(nodeCount=3, angleLimitRad=[0.4189, 0.6807, 0.8378],
                         collisionRadius=[0.0, 0.012, 0.014]),
    ),
    # Small cones around each rest direction limit folding on long chains.
    # Spheres match the standalone long-skirt groups in the reference mods.
    "skirt_long": dict(
        kind="skirt", mesh="body", windCoef=0.30, collisionShape=SHAPE_SPHERE,
        collisionFilterFlags=INNER_BODY_COLLISION_LAYER, groupCollisionFilterFlags=-1,
        settings=_setting(-10.5, 0.22, 0.16, 0.008, 0.0, 0.0, 0.0, 0.01,
                          stretch_interaction=0.5, angle_limit_interaction=0.5),
        nodePattern=dict(nodeCount=4, angleLimitRad=[math.radians(a) for a in (24, 22, 27, 30)],
                         collisionRadius=[0.0, 0.022, 0.028, 0.032]),
    ),
    "cape": dict(
        kind="cape", mesh="body", windCoef=1.0, collisionFilterFlags=4, collisionShape=SHAPE_SPHERE,
        settings=_setting(-10.4, 0.29, 0.1785, 0.016, 3.7, 3.05, 3.7, 0.01),
        nodePattern=dict(nodeCount=3, angleLimitRad=[0.4712, 0.8029, 0.9425],
                         collisionRadius=[0.0, 0.02, 0.022]),
    ),
    "ornament": dict(
        kind="ornament", mesh="body", windCoef=0.0, collisionFilterFlags=4, collisionShape=SHAPE_SPHERE,
        settings=_setting(-5.2, 0.42, 0.18, 0.045, 1.5, 1.5, 1.5, 0.01),
        nodePattern=dict(nodeCount=3, angleLimitRad=[0.0873, 0.1396, 0.2094],
                         collisionRadius=[0.0, 0.0, 0.0]),
    ),
    # Verified Ryouka T0 default lean template (61% of chains across Repi / Shinano / Chaos)
    "default_lean": dict(
        kind="ornament", mesh="body", windCoef=1.0, collisionFilterFlags=-1, collisionShape=SHAPE_SPHERE,
        settings=_setting(-7.0, 0.2, 0.2, 0.01, 2.0, 2.0, 2.0, 0.01),
        nodePattern=dict(nodeCount=4, angleLimitRad=[0.2618, 0.3491, 0.4363, 0.5236],
                         collisionRadius=[0.01, 0.01, 0.01, 0.01]),
    ),
    # Chaos calm-wind variant (windCoef=0, envWind=0) — eliminates wind blow-ups
    "default_calm": dict(
        kind="ornament", mesh="body", windCoef=0.0, collisionFilterFlags=-1, collisionShape=SHAPE_SPHERE,
        settings=_setting(-7.0, 0.2, 0.2, 0.01, 2.0, 2.0, 2.0, 0.0),
        nodePattern=dict(nodeCount=4, angleLimitRad=[0.2618, 0.3491, 0.4363, 0.5236],
                         collisionRadius=[0.01, 0.01, 0.01, 0.01]),
    ),
    # Chaos / Repi slow-sweep wing override (45..75 deg, low damping)
    "wing": dict(
        kind="wing", mesh="body", windCoef=0.0, collisionFilterFlags=-1, collisionShape=SHAPE_SPHERE,
        settings=_setting(-6.0, 0.12, 0.10, 0.004, 3.0, 3.0, 2.0, 0.0, second_damping=0.03),
        nodePattern=dict(nodeCount=4, angleLimitRad=[0.7854, 0.9599, 1.1345, 1.3090],
                         collisionRadius=[0.01, 0.01, 0.01, 0.01]),
    ),
    # Tinsley / Shinano / Chaos identical chest preset
    "chest": dict(
        kind="chest", mesh="body", windCoef=0.0, collisionFilterFlags=-1, collisionShape=SHAPE_SPHERE,
        settings=_setting(-4.0, 0.398413, 0.2, 0.05, 0.0, 0.0, 0.0, 0.0),
        nodePattern=dict(nodeCount=2, angleLimitRad=[0.2618, 0.5236],
                         collisionRadius=[0.01, 0.01]),
    ),
    # Tinsley long hanging drape (filter 8 outer cage, graded gravityCoef 0.2857 -> 1.0, wind=0)
    "drape": dict(
        kind="cape", mesh="body", windCoef=0.0, collisionFilterFlags=8, collisionShape=SHAPE_SPHERE,
        settings=_setting(-2.24, 0.167, 0.10521, 0.018, 4.8, 4.8, 4.8, 0.0),
        nodePattern=dict(nodeCount=6, angleLimitRad=[0.1745, 0.2583, 0.3421, 0.4258, 0.5096, 0.5934],
                         collisionRadius=[0.0, 0.014, 0.019, 0.028, 0.034, 0.037],
                         gravityCoef=[0.2857, 0.2857, 0.2857, 0.5536, 0.8616, 1.0]),
    ),
}

LINK_DEFAULTS = {
    "skirt": dict(distanceShrinkLimitCoef=0.68, distanceExpandLimitCoef=1.32,
                  base_node_radius=[0.0, 0.019, 0.019]),
    "cape": dict(distanceShrinkLimitCoef=0.76, distanceExpandLimitCoef=1.23,
                 base_node_radius=[0.0, 0.009, 0.009, 0.009, 0.009]),
}


def sample_pattern(pattern: dict, node_count: int):
    """Resample an angle/radius ramp to ``node_count`` nodes (root -> _End inclusive)."""
    if node_count < 2:
        raise ValueError("node_count must be >= 2 (at least one real bone + _End)")
    angles = list(pattern["angleLimitRad"])
    radii = list(pattern["collisionRadius"])

    def resample(vals):
        if node_count == 1:
            return [vals[0]]
        if len(vals) == 1:
            return [vals[0]] * node_count
        out = []
        for j in range(node_count):
            u = j * (len(vals) - 1) / (node_count - 1)
            lo = int(math.floor(u)); hi = min(len(vals) - 1, lo + 1); f = u - lo
            out.append(float(vals[lo]) * (1.0 - f) + float(vals[hi]) * f)
        return out
    return resample(angles), resample(radii)


def quat_from_x_to(direction):
    """Unit quaternion (x,y,z,w) for the shortest-arc rotation mapping +X onto direction.

    Matches Tinsley chain angleDir quaternions (R[:,0] == chain bone direction).
    """
    v = [float(x) for x in direction]
    n = math.sqrt(sum(x * x for x in v))
    if n < 1e-12:
        return [0.0, 0.0, 0.0, 1.0]
    x, y, z = v[0] / n, v[1] / n, v[2] / n
    # rotation taking (1,0,0) -> (x,y,z)
    w = 1.0 + x
    if w < 1e-8:
        # opposite direction: rotate 180 degrees about +Y
        return [0.0, 1.0, 0.0, 0.0]
    qx, qy, qz, qw = 0.0, -z, y, w
    ln = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    return [qx / ln, qy / ln, qz / ln, qw / ln]


def _directions_for_chain(points):
    n = len(points)
    dirs = []
    for i in range(n):
        if i < n - 1:
            d = [points[i + 1][k] - points[i][k] for k in range(3)]
        else:
            d = [points[i][k] - points[i - 1][k] for k in range(3)]
        if sum(x * x for x in d) < 1e-20:
            d = [0.0, -1.0, 0.0]
        dirs.append(d)
    return dirs


def preset_for_hair_length(real_bone_count: int) -> str:
    if real_bone_count <= 2:
        return "hair_short"
    if real_bone_count == 3:
        return "hair_mid"
    return "hair_long"


def preset_for_skirt_drop(drop_m: float) -> str:
    return "skirt_long" if drop_m >= 0.45 else "skirt"


def kind_for_preset(preset: str) -> str:
    return PRESETS[preset]["kind"]


def _make_node(pattern_angle, pattern_radius, direction, preset: dict, gravity_coef: float = 1.0):
    return dict(
        angleDir=quat_from_x_to(direction),
        angleLimitRad=float(pattern_angle), angleLimitDistance=0.0,
        angleLimitRestitution=0.0, angleLimitRestituteStopSpeed=0.1,
        collisionRadius=float(pattern_radius),
        collisionFilterFlags=int(preset["collisionFilterFlags"]),
        capsuleStretchRate0=1.0, capsuleStretchRate1=1.0,
        attrFlags=0, constraintJntNameHash=0,
        windCoef=float(preset.get("windCoef", 0.0)),
        angleMode=ANGLE_LIMIT_CONE, collisionShape=int(preset["collisionShape"]),
        attachType=0, rotationType=0, jiggleDataOffset=0,
        gravityCoef=float(gravity_coef), padding=0,
    )


def plan_links(chains, kind="skirt", root_gap_threshold=0.45, coverage_deg=300.0,
               axis_center=None, closed=None):
    """Plan adjacent-chain links for garment chains.

    ``chains`` items need ``end_name`` / ``group_name`` (terminate node name), ``nodes``
    (full node list root.._End, or counts) and ``root_pos`` / ``root_point`` [x,y,z].
    Chains are ordered by horizontal polar angle around ``axis_center`` (or the centroid of
    their roots). A closed ring is produced when there are >=3 chains covering at least
    ``coverage_deg`` degrees (largest angular gap <= 360-coverage); otherwise an open row
    is produced. Every consecutive pair is only linked when the horizontal root distance
    is within ``root_gap_threshold``.
    """
    if kind not in LINK_DEFAULTS:
        return []
    items = []
    for c in chains:
        p = c.get("root_pos") or c.get("root_point") or c.get("root")
        if p is None:
            raise ValueError("chain is missing root_pos")
        items.append((float(p[0]), float(p[2]), c))
    if len(items) < 2:
        return []
    if axis_center is None:
        cx = sum(x for x, _, _ in items) / len(items)
        cz = sum(z for _, z, _ in items) / len(items)
    else:
        cx, cz = float(axis_center[0]), float(axis_center[2] if len(axis_center) > 2 else axis_center[1])
    ordered = []
    for x, z, c in items:
        ang = math.atan2(x - cx, z - cz)
        ordered.append((ang, math.hypot(x - cx, z - cz), x, z, c))
    ordered.sort(key=lambda t: t[0])

    # angular coverage via largest gap
    angles = [t[0] for t in ordered]
    n = len(angles)
    gaps = []
    for i in range(n):
        nxt = angles[(i + 1) % n] + (2 * math.pi if i == n - 1 else 0.0)
        gaps.append(nxt - angles[i])
    max_gap_idx = max(range(n), key=lambda i: gaps[i])
    coverage = 2 * math.pi - gaps[max_gap_idx]
    if closed is None:
        # Front-open coats/capes use an open-row link path (N-1 edges) so panels never stitch across
        # the front opening; skirts close into a ring when >=3 panels span >= coverage_deg.
        if kind == "cape":
            closed = False
        else:
            closed = (n >= 3 and math.degrees(coverage) >= coverage_deg)
    # rotate the open-row ordering so it starts just after the largest gap
    if not closed:
        ordered = [ordered[(max_gap_idx + 1 + k) % n] for k in range(n)]

    pairs = []
    for i in range(n - (0 if closed else 1)):
        a = ordered[i]; b = ordered[(i + 1) % n]
        dist = math.hypot(a[2] - b[2], a[3] - b[3])
        if dist > root_gap_threshold:
            continue
        ca, cb = a[4], b[4]
        # For skirts, never cross-link chains with incompatible vertical drop / hem height (e.g.
        # an 82 cm floor-length skirt column stitched to a 7 cm waist tassel), which acts like a
        # vertical bungee cord yanking the skirt knee upward/backward. Capes/cloaks naturally
        # taper in hem length across adjacent panels so they are not filtered here.
        if kind == "skirt":
            ep_a = ca.get("end_pos"); ep_b = cb.get("end_pos")
            rp_a = ca.get("root_pos") or ca.get("root_point") or ca.get("root")
            rp_b = cb.get("root_pos") or cb.get("root_point") or cb.get("root")
            if ep_a is not None and ep_b is not None and rp_a is not None and rp_b is not None:
                drop_a = max(1e-4, abs(float(rp_a[1]) - float(ep_a[1])))
                drop_b = max(1e-4, abs(float(rp_b[1]) - float(ep_b[1])))
                if abs(float(ep_a[1]) - float(ep_b[1])) > 0.22 and (min(drop_a, drop_b) / max(drop_a, drop_b)) < 0.65:
                    continue
        pairs.append((ca, cb, dist))

    ld = LINK_DEFAULTS[kind]
    links = []
    for order, (ca, cb, dist) in enumerate(pairs):
        na = len(ca.get("nodes", [])) or int(ca.get("node_count", 0))
        nb = len(cb.get("nodes", [])) or int(cb.get("node_count", 0))
        count = min(na, nb)
        if count <= 0:
            continue
        base_rad = list(ld["base_node_radius"])
        radii = [base_rad[min(j, len(base_rad) - 1)] for j in range(count)]
        end_a = ca["end_name"]; end_b = cb["end_name"]
        links.append(dict(
            hashA=hash_wide(end_a), hashB=hash_wide(end_b),
            distanceShrinkLimitCoef=ld["distanceShrinkLimitCoef"],
            distanceExpandLimitCoef=ld["distanceExpandLimitCoef"],
            linkMode=0, connectFlags=1, linkAttrFlags=1, nodeCount=count,
            skipGroupA=0, skipGroupB=0, linkOrder=0,
            nodes=[dict(collisionRadius=r, collisionFilterFlags=INNER_BODY_COLLISION_LAYER) for r in radii],
            groupAName=end_a, groupBName=end_b, root_distance=float(dist),
        ))
    return links


def build_chain_document(chains, colliders, links=None):
    """Build a chain document from chain descriptions.

    Each chain description:
      ``end_name``: terminate bone name (e.g. ``PH_20_hair_00_End``)
      ``preset``: key in ``PRESETS``
      ``bones``: list of point [x,y,z] root -> last real bone
      ``end_pos``: point [x,y,z] of the _End bone
      ``settingID`` (optional): overrides preset-based setting assignment
    """
    settings = []
    preset_to_setting = {}
    groups = []
    chain_meta = []
    long_skirt_hashes = set()
    for ci, c in enumerate(chains):
        preset_name = c["preset"]
        preset = PRESETS[preset_name]
        if preset_name not in preset_to_setting:
            s = dict(preset["settings"])
            s["id"] = len(settings)
            s["index"] = len(settings)
            settings.append(s)
            preset_to_setting[preset_name] = s["id"]
        sid = int(c.get("settingID", preset_to_setting[preset_name]))
        pts = [list(map(float, p)) for p in c["bones"]] + [list(map(float, c["end_pos"]))]
        n = len(pts)
        angles, radii = sample_pattern(preset["nodePattern"], n)
        g_pat = preset["nodePattern"].get("gravityCoef")
        if g_pat:
            g_coefs, _ = sample_pattern({"angleLimitRad": g_pat, "collisionRadius": g_pat}, n)
        else:
            g_coefs = [1.0] * n
        dirs = _directions_for_chain(pts)
        nodes = [_make_node(angles[j], radii[j], dirs[j], preset, gravity_coef=g_coefs[j]) for j in range(n)]
        g = dict(
            index=ci, termOffset=0, nodeOffset=0, settingID=sid, nodeCount=n,
            rotationOrder=0, autoBlendCheckNodeNo=0, windID=0,
            terminateNodeName=c["end_name"], terminateNodeNameHash=hash_wide(c["end_name"]),
            attrFlags=33971, collisionFilterFlags=preset.get("groupCollisionFilterFlags", 0),
            extraNodeLocalPos=[0.0, 0.0, 0.0],
            tag0=0, tag1=0, tag2=0, tag3=0, dampingNoise0=0.0, dampingNoise1=0.0,
            endRotConstMax=12.5, subGroupCount=0, colliderQualityLevel=0,
            clspFlags0=-1, clspFlags1=-1, subGroupDataOffset=0, nodes=nodes, subGroups=[],
        )
        groups.append(g)
        if preset_name == "skirt_long":
            long_skirt_hashes.add(g["terminateNodeNameHash"])
        chain_meta.append(dict(index=ci, end_name=c["end_name"], preset=preset_name,
                               kind=preset["kind"], nodeCount=n, settingID=sid,
                               points=pts))
    doc = dict(
        header=dict(version=CHAIN_VERSION, magic="chan", **_HEADER_DEFAULTS),
        settings=settings, collisions=[dict(x) for x in colliders], groups=groups,
        links=[],
    )
    for l in links or ():
        # A link tethers all corresponding nodes. Long panels need to move
        # independently against the leg cage even when reusing an older plan.
        if l["hashA"] in long_skirt_hashes or l["hashB"] in long_skirt_hashes:
            continue
        rec = {k: v for k, v in l.items() if k not in ("groupAName", "groupBName", "root_distance")}
        rec["index"] = len(doc["links"])
        rec["nodeOffset"] = 0
        rec["nodes"] = [dict(x) for x in l.get("nodes", [])]
        doc["links"].append(rec)
    return doc


# --------------------------------------------------------------------------- read-only validation
def resolve_chain_layout(doc: dict, bones_by_name: dict):
    """Validate a chain document against a skeleton ``{boneName: parentName}`` mapping.

    Returns a report dict with unresolved counts and per-group resolved chains.
    """
    name_to_hash = {hash_wide(n): n for n in bones_by_name}
    out = dict(groups=[], links=[], collisions=[], unresolvedGroups=0, unresolvedLinks=0,
               unresolvedCollisions=0)
    group_by_hash = {}
    for g in doc["groups"]:
        term = g.get("terminateNodeName", "")
        hash_ok = (g.get("terminateNodeNameHash") == hash_wide(term))
        chain = []
        ok = term in bones_by_name and hash_ok
        if ok:
            cur = term
            chain = [cur]
            for _ in range(g["nodeCount"] - 1):
                cur = bones_by_name.get(cur)
                if cur is None:
                    ok = False
                    break
                chain.append(cur)
            chain = list(reversed(chain))
        root_parent = bones_by_name.get(chain[0]) if ok and chain else None
        if root_parent is None:
            ok = False
        out["groups"].append(dict(index=g["index"], terminateNodeName=term, nodeCount=g["nodeCount"],
                                  resolvedChainRootToTip=chain, resolvedOk=ok,
                                  rootParentBone=root_parent, hashOk=hash_ok))
        if not ok:
            out["unresolvedGroups"] += 1
        group_by_hash[g.get("terminateNodeNameHash", 0)] = g
    for l in doc["links"]:
        ga = group_by_hash.get(l.get("hashA")); gb = group_by_hash.get(l.get("hashB"))
        ok = bool(ga and gb and l.get("nodeCount", 0) <= min(ga["nodeCount"], gb["nodeCount"])
                  and len(l.get("nodes", [])) >= l.get("nodeCount", 0))
        out["links"].append(dict(index=l.get("index", 0), hashA=l.get("hashA"), hashB=l.get("hashB"),
                                 groupAName=ga["terminateNodeName"] if ga else None,
                                 groupBName=gb["terminateNodeName"] if gb else None,
                                 nodeCount=l.get("nodeCount", 0), resolvedOk=ok))
        if not ok:
            out["unresolvedLinks"] += 1
    for c in doc["collisions"]:
        jn = name_to_hash.get(c.get("jointNameHash"))
        pn = name_to_hash.get(c.get("pairJointNameHash"))
        ok = bool(jn and pn and c.get("jointNameHash") == hash_wide(jn)
                  and c.get("pairJointNameHash") == hash_wide(pn))
        out["collisions"].append(dict(index=c.get("index", 0), joint=jn, pairJoint=pn, resolvedOk=ok))
        if not ok:
            out["unresolvedCollisions"] += 1
    return out
