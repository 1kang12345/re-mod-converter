-- Generic RE4R cutscene guard for converted character-replacement MODs.
-- Supports two-phase ownership-checked writes (pre UpdateMotion restore + UpdateJointExpression apply),
-- neck local-translation clamping, and mesh-measured 8-point foot sole probing with optional per-cutscene lock.
-- Requires REFramework. All lengths are metres in world/bone-local space.

local CFG = {
    logTag = "[RE4R Cutscene Guard]",
    actorPrefixes = { "^ch0a0", "^cha00", "^ch0a" },
    -- Optional unique bone that only this MOD has; nil = don't require one.
    marker = nil,
    -- Optional base-pose fingerprint: { joint="L_Shin", base={x,y,z}, tol=0.001 }.
    signature = nil,

    enableNeck = true,
    neckLimits = { Neck_0 = 0.023, Neck_1 = 0.018, Head = 0.022 },
    neckScale = 1.0,
    neckIgnoreAbove = 0.40,

    enableFootLift = true,
    footLiftMax = 0.140,
    liftRate = 0.145,         -- m/s cap when lockPerCutscene == false
    persistTime = 0.15,       -- direction must persist this long before changing
    deadband = 0.006,
    settleEpsilon = 0.0003,
    holdTime = 0.40,          -- seconds after cutscene ends before resetting locked lift
    lockPerCutscene = true,   -- calibrate lift once per cutscene to eliminate camera-cut bounce
    stateResetGap = 0.18,
    teleportDistance = 0.36,

    -- Auto-measured 8-point sole probes in L/R_Foot and L/R_Toe bone-local space (metres).
    -- Populated automatically by toolkit.re4r.cutscene_guard from the converted character mesh.
    soleProbes = {
        L = {
            foot = { { 0.0, -0.089, -0.061 }, { 0.0, -0.089, 0.008 } },
            toe  = { { 0.0, -0.028,  0.009 }, { 0.0, -0.021, 0.081 } },
        },
        R = {
            foot = { { 0.0, -0.089, -0.061 }, { 0.0, -0.089, 0.008 } },
            toe  = { { 0.0, -0.028,  0.009 }, { 0.0, -0.021, 0.081 } },
        },
    },
}

local writes, bindings, actorState = {}, {}, {}
local lockedLift, lastActiveTime = nil, 0
local puppetType, motionType, actorType
local traces = {}
local nextScan, retry, lastError = 0, 0, nil

local function call(obj, method, ...)
    if not obj then return nil end
    local ok, r = pcall(obj.call, obj, method, ...)
    if ok then return r end
    return nil
end
local function note(key, message)
    if not traces[key] and log and log.info then
        traces[key] = true
        log.info(CFG.logTag .. " " .. message)
    end
end
local function elements(col)
    if not col then return {} end
    local ok, arr = pcall(function() return col:get_elements() end)
    if ok and type(arr) == "table" then return arr end
    local out = {}
    local n = call(col, "get_Count") or call(col, "get_Length") or call(col, "get_size") or 0
    for i = 0, math.min(n, 512) - 1 do
        local v = call(col, "get_Item", i) or call(col, "GetValue", i) or call(col, "get_element", i)
        if v then out[#out + 1] = v end
    end
    return out
end

-- ---------------------------------------------------------------- two-phase restore / write
local function restore()
    for i = #writes, 1, -1 do
        local w = writes[i]
        writes[i] = nil
        local j = w.joint
        if call(j, "get_Valid") then
            local p = call(j, "get_LocalPosition")
            if p and math.abs(p.x - w.x) + math.abs(p.y - w.y) + math.abs(p.z - w.z) < 0.00008 then
                pcall(j.call, j, "set_LocalPosition", w.original)
            end
        end
    end
end

local function write_local(joint, x, y, z)
    local p = call(joint, "get_LocalPosition")
    if not p then return end
    writes[#writes + 1] = { joint = joint, x = x, y = y, z = z, original = Vector3f.new(p.x, p.y, p.z) }
    pcall(joint.call, joint, "set_LocalPosition", Vector3f.new(x, y, z))
end

-- ---------------------------------------------------------------- neck local-translation clamp
local function apply_neck(transform)
    if not CFG.enableNeck then return end
    for name, rawLimit in pairs(CFG.neckLimits) do
        local joint = call(transform, "getJointByName", name)
        if joint and call(joint, "get_Valid") then
            local base = call(joint, "get_BaseLocalPosition")
            local actual = call(joint, "get_LocalPosition")
            if base and actual then
                local x, y, z = actual.x - base.x, actual.y - base.y, actual.z - base.z
                local length = math.sqrt(x * x + y * y + z * z)
                local limit = rawLimit * CFG.neckScale
                if length == length and length > limit and length <= CFG.neckIgnoreAbove then
                    local f = limit / length
                    write_local(joint, base.x + x * f, base.y + y * f, base.z + z * f)
                    note("neck", string.format("clamped %s %.1f mm", name, length * 1000))
                end
            end
        end
    end
end

-- ---------------------------------------------------------------- 8-point sole lift (root-only)
local function smooth01(x)
    x = math.max(0, math.min(x, 1))
    return x * x * (3 - 2 * x)
end
local function world_y(m, v)
    local a, b, c, p = m[0], m[1], m[2], m[3]
    return p.y + a.y * v[1] + b.y * v[2] + c.y * v[3]
end
local function lift_root(root, transform, amount)
    local parent = call(root, "get_Parent") or transform
    local m = call(parent, "get_WorldMatrix")
    local p = call(root, "get_LocalPosition")
    if not (m and p) then return end
    local function delta(axis)
        local norm = axis.x * axis.x + axis.y * axis.y + axis.z * axis.z
        return norm > 0.0001 and axis.y * amount / norm or 0
    end
    write_local(root, p.x + delta(m[0]), p.y + delta(m[1]), p.z + delta(m[2]))
end

local function measure_side_need(transform, side, ground, scale)
    local joints = {}
    for _, n in ipairs({ "Thigh", "Foot", "Toe" }) do
        local j = call(transform, "getJointByName", side .. "_" .. n)
        if not j or not call(j, "get_Valid") then return nil end
        joints[n] = j
    end
    local thigh = call(joints.Thigh, "get_WorldMatrix")
    local foot = call(joints.Foot, "get_WorldMatrix")
    local toe = call(joints.Toe, "get_WorldMatrix")
    if not (thigh and foot and toe) then return nil end

    local probes = CFG.soleProbes and CFG.soleProbes[side]
    if not probes then return nil end
    local sole = math.huge
    for _, pt in ipairs(probes.foot or {}) do
        sole = math.min(sole, world_y(foot, pt))
    end
    for _, pt in ipairs(probes.toe or {}) do
        sole = math.min(sole, world_y(toe, pt))
    end
    if sole == math.huge then return nil end

    local span = (thigh[3].y - foot[3].y) / scale
    local gap = (ground - sole) / scale
    local conf = smooth01((span - 0.17) / 0.27) * smooth01((0.45 - gap) / 0.14)
    local rawNeed = math.max(0, ground - sole - 0.0015 * scale)
    return math.min(rawNeed, CFG.footLiftMax * scale) * conf
end

local function actor_gate(transform)
    if CFG.marker then
        local m = call(transform, "getJointByName", CFG.marker)
        if not (m and call(m, "get_Valid")) then return false end
    end
    if CFG.signature then
        local j = call(transform, "getJointByName", CFG.signature.joint)
        local b = j and call(j, "get_BaseLocalPosition")
        if not b then return false end
        local r = CFG.signature.base
        local tol = CFG.signature.tol or 0.001
        if math.abs(b.x - r[1]) > tol or math.abs(b.y - r[2]) > tol or math.abs(b.z - r[3]) > tol then
            return false
        end
    end
    return true
end

local function apply_lift(transform, now, states)
    if not CFG.enableFootLift then return end
    local root = call(transform, "getJointByName", "root")
    local hip = call(transform, "getJointByName", "Hip")
    if not (root and hip and call(root, "get_Valid") and call(hip, "get_Valid")) then return end

    if CFG.lockPerCutscene and lockedLift ~= nil then
        if lockedLift > CFG.settleEpsilon then
            lift_root(root, transform, lockedLift)
        end
        return
    end

    local h = call(hip, "get_WorldMatrix")
    local r = call(root, "get_WorldMatrix")
    if not (h and r) then return end
    local scale = math.sqrt(h[0].y * h[0].y + h[1].y * h[1].y + h[2].y * h[2].y)
    if not (scale > 0.8 and scale < 1.2 and r[1].y > 0.90 * scale and h[1].y > 0.38 * scale) then return end
    local height = (h[3].y - r[3].y) / scale
    if height < 0.27 or height > 1.2 then return end
    if not actor_gate(transform) then return end

    local needL = measure_side_need(transform, "L", r[3].y, scale)
    local needR = measure_side_need(transform, "R", r[3].y, scale)
    if not needL or not needR then return end
    local target = math.min(math.max(needL, needR), CFG.footLiftMax * scale)

    if CFG.lockPerCutscene then
        lockedLift = target
        if lockedLift > CFG.settleEpsilon then
            lift_root(root, transform, lockedLift)
            note("lift", string.format("locked cutscene root lift %.1f mm", lockedLift * 1000))
        end
        return
    end

    local key = transform:get_address()
    local state = actorState[key]
    local stamp = call(root, "get_Position")
    if not state or now - state.time > CFG.stateResetGap or not stamp
        or math.abs(stamp.x - state.x) + math.abs(stamp.y - state.y) + math.abs(stamp.z - state.z) > CFG.teleportDistance then
        state = {}
    end
    local amount = state.amount or target
    local dt = math.min(0.05, math.max(0.001, now - (state.time or now)))
    local err = target - amount
    local dir = err > 0.012 and 1 or err < -0.012 and -1 or 0
    if dir ~= state.direction then
        state.direction, state.since = dir, now
    elseif dir ~= 0 and now - (state.since or now) > CFG.persistTime then
        local change = math.min(math.max(math.abs(err) - CFG.deadband, 0), CFG.liftRate * dt)
        amount = amount + dir * change
    end
    if target < 0.001 and amount < 0.007 then amount = 0 end
    state.time, state.x, state.y, state.z, state.amount = now, stamp.x, stamp.y, stamp.z, amount
    states[key] = state
    if amount > CFG.settleEpsilon then
        lift_root(root, transform, amount)
        note("lift", string.format("raised cutscene root %.1f mm", amount * 1000))
    end
end

-- ---------------------------------------------------------------- cutscene detection
local function is_cut(obj)
    puppetType = puppetType or sdk.typeof("chainsaw.TimelineEventPuppetChara")
    local puppet = obj:call("getComponent(System.Type)", puppetType)
    if puppet and call(puppet, "get_IsPlaying") and call(puppet, "get_CharacterKindID") == 100000 then return true end

    motionType = motionType or sdk.typeof("via.motion.Motion")
    local motion = call(obj, "getComponent", motionType)
    local layer = motion and call(motion, "getLayer", 0)
    local node = layer and call(layer, "get_HighestWeightMotionNode")
    if node and call(node, "get_Active") and (call(node, "get_Weight") or 0) > 0.9 then
        local name = string.lower(call(node, "get_MotionName") or "")
        if name:match("^cha00%d_00_c%d+%a?$") then return true end
    end

    actorType = actorType or sdk.typeof("via.motion.ActorMotion")
    local actor = call(obj, "getComponent", actorType)
    local track = actor and call(actor, "getLayer", 0)
    if track and call(track, "get_MotionBankID") == 0 and (call(track, "get_BlendRate") or 0) >= 0.9 then
        local id, frame = call(track, "get_MotionID"), call(track, "get_Frame")
        if id and id >= 0 and id < 0xffffffff and frame and frame >= 0 then return true end
    end
    return false
end

local function name_matches(name)
    name = string.lower(name or "")
    for _, pat in ipairs(CFG.actorPrefixes) do
        if name:match(pat) then return true end
    end
    return false
end

local function scan(fsm)
    local out = {}
    for _, obj in ipairs(elements(call(fsm, "get_BindGameObjects"))) do
        if obj and call(obj, "get_Valid") and name_matches(call(obj, "get_Name")) then out[#out + 1] = obj end
    end
    return out
end

local puppets, refresh = {}, 0
local function process_transform(t, now, states)
    if not t then return end
    apply_neck(t)
    apply_lift(t, now, states)
end

local function process_puppet(p, now, seen, states)
    if not call(p, "get_IsPlaying") or call(p, "get_CharacterKindID") ~= 100000 then return end
    local obj = call(p, "get_GameObject")
    if not obj or not call(obj, "get_Valid") or call(obj, "get_Draw") == false then return end
    local t = call(obj, "get_Transform")
    if t and not seen[t:get_address()] then
        seen[t:get_address()] = true
        process_transform(t, now, states)
    end
end

local function direct(now, seen, states)
    if now >= refresh then
        refresh = now + 0.35
        puppets = {}
        local mgr = sdk.get_native_singleton("via.SceneManager")
        local typ = sdk.find_type_definition("via.SceneManager")
        local scene = mgr and typ and sdk.call_native_func(mgr, typ, "get_CurrentScene")
        puppetType = puppetType or sdk.typeof("chainsaw.TimelineEventPuppetChara")
        local items = scene and puppetType and call(scene, "findComponents", puppetType)
        if items then puppets = elements(items) end
    end
    for _, p in ipairs(puppets) do
        local ok, err = pcall(process_puppet, p, now, seen, states)
        if not ok then note("puppetError", tostring(err)) end
    end
end

local function update(now)
    local seen, states = {}, {}
    local ok, err = pcall(direct, now, seen, states)
    if not ok then note("directError", tostring(err)) end

    local mgr = sdk.get_managed_singleton("chainsaw.TimelineEventManager")
    local list = mgr and mgr:get_field("_PlayerInfoList")
    local count = list and call(list, "get_Count") or 0
    local active = {}
    if count > 0 then
        for i = 0, count - 1 do
            local info = call(list, "get_Item", i)
            local status = info and call(info, "get_CurrentStatus")
            if status and status >= 2 and status <= 5 then
                local fsm = call(info, "get_TimelineFsm2")
                if fsm then
                    local key = fsm:get_address()
                    local slot = bindings[key]
                    if not slot or now >= slot.untilTime then
                        slot = { objects = scan(fsm), untilTime = now + 0.15 }
                    end
                    active[key] = slot
                    for _, obj in ipairs(slot.objects) do
                        if call(obj, "get_Valid") and call(obj, "get_Draw") ~= false and call(obj, "get_DrawSelf") ~= false then
                            local t = call(obj, "get_Transform")
                            if t and not seen[t:get_address()] and is_cut(obj) then
                                seen[t:get_address()] = true
                                process_transform(t, now, states)
                            end
                        end
                    end
                end
            end
        end
    end
    bindings = active
    actorState = states
    if next(seen) or next(active) then
        lastActiveTime = now
        nextScan = 0
    else
        if lockedLift ~= nil and (now - lastActiveTime) > CFG.holdTime then
            lockedLift = nil
        end
        nextScan = now + 0.06
    end
end

re.on_pre_application_entry("UpdateMotion", restore)
re.on_application_entry("UpdateJointExpression", function()
    if #writes > 0 then return end
    local now = os.clock()
    if now < nextScan or now < retry then return end
    local ok, err = pcall(update, now)
    if not ok then
        restore()
        bindings, actorState, lockedLift = {}, {}, nil
        retry = now + 1
        if lastError ~= tostring(err) then
            lastError = tostring(err)
            if log and log.warn then log.warn(CFG.logTag .. " " .. lastError) end
        end
    end
end)
re.on_script_reset(function()
    restore()
    bindings, actorState, puppets, lockedLift = {}, {}, {}, nil
    nextScan, retry = 0, 0
end)
