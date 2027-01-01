"""Build Warfarin RE4R body/face/hair meshes from the PMX source using the Shu-Arknights rig template.
Runs inside Blender 4.3.2 headless (needs addon modules only; no operator/console toggle).
All outputs stay under D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon.
"""
import sys, os, json, math, hashlib, shutil, traceback
from pathlib import Path
import numpy as np

ROOT = Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE4R_Leon')
sys.path.insert(0, r'D:\tools\blender\portable\scripts\addons')
from RE_Mesh_Editor.modules import gen_functions as gf
from RE_Mesh_Editor.modules.mesh import file_re_mesh as fmesh
from RE_Mesh_Editor.modules.mdf import file_re_mdf as fmdf

def _read_string_bugfix(fo):
    buf = bytearray()
    while True:
        c = fo.read(1)
        if not c or c == b'\x00':
            break
        buf.extend(c)
    return buf.decode('utf-8', 'replace')
gf.read_string = _read_string_bugfix
fmesh.read_string = _read_string_bugfix
fmdf.read_string = _read_string_bugfix

from RE_Mesh_Editor.modules.mesh.file_re_mesh import (
    readREMesh, writeREMesh, ParsedREMeshToREMesh, AABB, Sphere, Vec4, meshFileVersionToNewVersionDict, getNearestRemapVersion
)
from RE_Mesh_Editor.modules.mesh.re_mesh_parse import ParsedREMesh, SubMesh, LODLevel, VisconGroup

SHU = ROOT / 'ref/shu/Shu-Arknights/natives/STM/_Chainsaw/Character/ch/cha0/cha000'
TEMPLATE_PATHS = {
    'body': SHU / '00/cha000_00.mesh.221108797',
    'face': SHU / '10/cha000_10.mesh.221108797',
    'hair': SHU / '20/cha000_20.mesh.221108797',
}
OUT_DIRS = {
    'body': ROOT / 'work/mesh_out/cha000_00',
    'face': ROOT / 'work/mesh_out/cha000_10',
    'hair': ROOT / 'work/mesh_out/cha000_20',
}
MESH_VER = 221108797

# Source PMX material index -> ASCII name and albedo key used for MDF/texture paths
MAT_INFO = {
    0:  ('Warfarin_FirstAidKit',    'FirstAidKit'),
    1:  ('Warfarin_Flw',            'Flw'),
    2:  ('Warfarin_Glass',          'FirstAidKit'),
    3:  ('Warfarin_MedicineBottle', 'MedicineBottle'),
    4:  ('Warfarin_Fabric',         'Fabric'),
    5:  ('Warfarin_Metal',          'Metal'),
    6:  ('Warfarin_Jacket',         'Jacket'),
    7:  ('Warfarin_Skin',           'Skin'),
    8:  ('Warfarin_Shorts',         'SolidGray'),
    9:  ('Warfarin_Gloves',         'Gloves'),
    10: ('Warfarin_Bow',            'Bow'),
    11: ('Warfarin_Cloak',          'Cloak'),
    12: ('Warfarin_Dress',          'Dress'),
    13: ('Warfarin_Eye',            'Eye'),
    14: ('Warfarin_Hair',           'Hair'),
    15: ('Warfarin_Hat',            'Hat'),
    16: ('Warfarin_Face',           'Face'),
    17: ('Warfarin_Brow',           'Brow'),
    18: ('Warfarin_EyeSocket',      'SolidGray'),
    19: ('Warfarin_Lip',            'Lip'),
    20: ('Warfarin_Teeth',          'Teeth'),
    21: ('Warfarin_Neck',           'SolidGray'),
    22: ('Warfarin_Shoe',           'Shoe'),
    23: ('Warfarin_Sleeve',         'Sleeve'),
}
GROUPS = {
    'body': [0,1,2,3,4,5,6,7,8,9,10,11,12,21,22,23],
    'face': [16,13,17,18,19,20],
    'hair': [14,15],
}

CANON_TO_TEMPLATE = {
    'root':'root','hips':'Hip','spine_0':'Spine_0','spine_1':'Spine_1','spine_2':'Spine_2',
    'neck_0':'Neck_0','head':'Head',
    'l_arm_clavicle':'L_Shoulder','l_arm_humerus':'L_UpperArm','l_arm_radius':'L_Forearm','l_arm_wrist':'L_Hand',
    'r_arm_clavicle':'R_Shoulder','r_arm_humerus':'R_UpperArm','r_arm_radius':'R_Forearm','r_arm_wrist':'R_Hand',
    'l_leg_femur':'L_Thigh','l_leg_tibia':'L_Shin','l_leg_ankle':'L_Foot','l_leg_ball':'L_Toe',
    'r_leg_femur':'R_Thigh','r_leg_tibia':'R_Shin','r_leg_ankle':'R_Foot','r_leg_ball':'R_Toe',
}
for side, sd in [('l','L'),('r','R')]:
    for fsrc, tre in [('thumb','Thumb'),('index','Index'),('middle','Middle'),('ring','Ring'),('little','Pinky')]:
        for k in range(3):
            CANON_TO_TEMPLATE[f'{side}_hand_{fsrc}_{k}'] = f'{sd}_Thumb{k+1}' if fsrc=='thumb' else f'{sd}_{fre}F{k+1}' if False else f'{sd}_{tre}F{k+1}'

FINGER_CANON = {f'{s}_hand_{f}_{k}' for s in ('l','r') for f in ('thumb','index','middle','ring','little') for k in range(3)}

def sha(b): return hashlib.sha256(b).hexdigest()

def mat_translation(mat4x4):
    a = np.asarray(mat4x4.matrix, dtype=np.float64)
    if a.ndim == 1:
        a = a.reshape(4, 4)
    # row-vector convention: translation in last row
    return a[3, :3].copy()

def rot_from_vec(axis, angle):
    axis = np.asarray(axis, dtype=np.float64)
    n = np.linalg.norm(axis)
    if n < 1e-12:
        return np.eye(3)
    x, y, z = axis / n
    c, s = math.cos(angle), math.sin(angle)
    C = 1.0 - c
    return np.array([[c+x*x*C, x*y*C-z*s, x*z*C+y*s],
                     [y*x*C+z*s, c+y*y*C, y*z*C-x*s],
                     [z*x*C-y*s, z*y*C+x*s, c+z*z*C]], dtype=np.float64)

def rotation_between(u, v):
    u = np.asarray(u,float); v=np.asarray(v,float)
    u = u/np.linalg.norm(u); v=v/np.linalg.norm(v)
    axis = np.cross(u, v); sn = np.linalg.norm(axis); cs = float(np.clip(u@v,-1,1))
    if sn < 1e-12:
        if cs > 0: return np.eye(3)
        # 180 deg: pick arbitrary orthogonal axis
        t = np.array([1.0,0,0]) if abs(u[0])<0.9 else np.array([0,1.0,0])
        ax = np.cross(u,t); ax/=np.linalg.norm(ax)
        return rot_from_vec(ax, math.pi)
    return rot_from_vec(axis/sn, math.atan2(sn, cs))

def normalize_rows(a, eps=1e-12):
    n = np.linalg.norm(a, axis=1, keepdims=True)
    return a / np.maximum(n, eps)

def compute_tangents_i8(P, N, UV, F):
    V = len(P)
    T = np.zeros((V,3), np.float64)
    B = np.zeros((V,3), np.float64)
    p0 = P[F[:,0]]; p1 = P[F[:,1]]; p2 = P[F[:,2]]
    e1 = p1-p0; e2 = p2-p0
    d1 = UV[F[:,1]]-UV[F[:,0]]; d2 = UV[F[:,2]]-UV[F[:,0]]
    det = d1[:,0]*d2[:,1] - d2[:,0]*d1[:,1]
    inv = np.where(np.abs(det)>1e-20, 1.0/np.where(np.abs(det)>1e-20, det, 1.0), 0.0)
    triT = (e1*d2[:,1,None] - e2*d1[:,1,None]) * inv[:,None]
    triB = (e2*d1[:,0,None] - e1*d2[:,0,None]) * inv[:,None]
    np.add.at(T, F[:,0], triT); np.add.at(T, F[:,1], triT); np.add.at(T, F[:,2], triT)
    np.add.at(B, F[:,0], triB); np.add.at(B, F[:,1], triB); np.add.at(B, F[:,2], triB)
    t = T - N * np.sum(N*T, axis=1, keepdims=True)
    tn = np.linalg.norm(t, axis=1)
    bad = tn < 1e-10
    if bad.any():
        # build any stable tangent perpendicular to N
        ref = np.tile(np.array([1.0,0.0,0.0]), (bad.sum(),1))
        near_x = np.abs(N[bad,0]) > 0.9
        ref[near_x] = [0.0,1.0,0.0]
        alt = np.cross(N[bad], ref)
        alt = normalize_rows(alt)
        t[bad] = alt
        tn[bad] = 1.0
    t = t / tn[:,None]
    b = B - N * np.sum(N*B, axis=1, keepdims=True)
    sign = np.where(np.sum(np.cross(N,t)*b, axis=1) < 0, -1.0, 1.0)
    # if bitangent degenerated, default +1
    sign = np.where(np.linalg.norm(b,axis=1) < 1e-10, 1.0, sign)
    tq = (np.floor(t*1.001*127.0).astype(np.int64) & 0xFF).astype(np.uint8).view(np.int8)
    sq = (np.floor(sign*127.0).astype(np.int64) & 0xFF).astype(np.uint8).view(np.int8)
    out = np.concatenate([tq, sq[:,None]], axis=1).astype(np.int8)
    return out, float(np.mean(sign>0))

def load_source():
    s = np.load(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE6_Leon\build\source.npz')
    v = s['v'].astype(np.float64); n = s['n'].astype(np.float64); uv = s['uv'].astype(np.float64)
    faces = s['faces'].astype(np.int64); ids = s['ids'].astype(np.int64); w = s['weights'].astype(np.float64)
    assert v.shape == (51645,3) and faces.shape == (62026,3) and ids.shape == (51645,4)
    assert np.allclose(w.sum(1),1.0,atol=1e-6) and w.min()>=0
    src_json = json.loads(Path(r'D:\Documents\re-mod-workspace\projects\Warfarin_RE6_Leon\reports\source.json').read_text('utf-8'))
    pmx = json.loads((ROOT/'meta/pmx_node_clean.json').read_text('utf-8'))
    mp = json.loads((ROOT/'meta/warfarin_to_re4r_bone_map.json').read_text('utf-8'))
    assert len(pmx['bones']) == 268 == len(src_json['bones'])
    sp = np.array([b['p'] for b in src_json['bones']], dtype=np.float64)  # already RE coords (front +Z)
    direct, fold = mp['directMap'], mp['foldToAncestorMap']
    canon_by_bone = [None]*268
    method_by_bone = [None]*268
    for b in pmx['bones']:
        i = b['index']; nm = b['name']
        if nm in direct:
            canon_by_bone[i] = direct[nm]; method_by_bone[i] = 'direct'
        elif nm in fold:
            canon_by_bone[i] = fold[nm]; method_by_bone[i] = 'fold'
    return v,n,uv,faces,ids,w,src_json,pmx,mp,sp,canon_by_bone,method_by_bone

def load_template(kind):
    rm = readREMesh(str(TEMPLATE_PATHS[kind]), None)
    pm = ParsedREMesh(); pm.ParseREMesh(rm)
    return rm, pm

def get_role_masses(ids, w, canon_by_bone):
    N = len(ids)
    mass = {}
    for i in range(N):
        for j in range(4):
            wt = w[i,j]
            if wt <= 0: continue
            bid = int(ids[i,j]); role = canon_by_bone[bid]
            if role is None:
                raise RuntimeError(f'unmapped weighted source bone {bid}')
            mass.setdefault(role, np.zeros(N, np.float64))[i] += wt
    return mass

def main():
    v,n,uv,faces,ids,w,src_json,pmx,mp,sp,canon_by_bone,method_by_bone = load_source()
    direct, fold = mp['directMap'], mp['foldToAncestorMap']
    # validate all 244 weighted bones mapped, and finger mapping 1:1
    weighted_bones = sorted(set(int(x) for x in ids[w>0]))
    unmapped = [i for i in weighted_bones if canon_by_bone[i] is None]
    assert not unmapped, unmapped
    finger_rows = []; finger_tip_folds = []
    for i in weighted_bones:
        role = canon_by_bone[i]
        if role in FINGER_CANON:
            nm = pmx['bones'][i]['name']
            rec = (i, nm, role, CANON_TO_TEMPLATE[role], int(((ids==i)&(w>0)).sum()), float(w[ids==i].sum()))
            if method_by_bone[i] == 'direct':
                finger_rows.append(rec)
            else:
                finger_tip_folds.append(rec)
    assert len(finger_rows)==30 and len({r[3] for r in finger_rows})==30 and len({r[0] for r in finger_rows})==30, len(finger_rows)
    assert len({r[3] for r in finger_tip_folds}) <= 10 and all(r[1].endswith('先') for r in finger_tip_folds), finger_tip_folds
    print('Weighted source bones mapped:',len(weighted_bones),'finger direct 1:1:',len(finger_rows),'folded finger-tip end bones:',len(finger_tip_folds))

    # Load templates (body skeleton is the authoritative RE4R target bind pose)
    tpl = {}
    for kind in ('body','face','hair'):
        rm,pm = load_template(kind)
        tpl[kind]=(rm,pm)
        print('template',kind,'bones',len(pm.skeleton.boneList),'weighted',len(pm.skeleton.weightedBones),'uv2',pm.bufferHasUV2,'color',pm.bufferHasColor,'intfaces',pm.bufferHasIntFaces,'shadow',len(pm.shadowMeshLinkedLODList),'mats',pm.materialNameList)

    # target bind positions from body template (RE coords)
    body_sk = tpl['body'][1].skeleton
    bone_idx_by_name = {b.boneName:b.boneIndex for b in body_sk.boneList}
    tb = {b.boneName: mat_translation(b.worldMatrix) for b in body_sk.boneList}
    for req in ['Hip','Spine_0','Spine_1','Spine_2','Neck_0','Neck_1','Head','L_Shoulder','L_UpperArm','L_Forearm','L_Hand','R_UpperArm','R_Forearm','R_Hand','L_Thigh','L_Shin','L_Foot','L_Toe'] + [CANON_TO_TEMPLATE[c] for c in FINGER_CANON]:
        assert req in bone_idx_by_name, req

    # --- body warp (adapted from the verified Warfarin RE6 bind.py, retargeted to RE4R bind joints) ---
    scale = float(tb['L_UpperArm'][1] / sp[22,1])
    src_land_i = [94,93,92,22,14,15]
    tgt_land_n = ['L_Foot','L_Shin','L_Thigh','L_UpperArm','Neck_0','Head']
    src_top = float(v[:,1].max())
    y_anchors = np.array([0.0, sp[94,1], sp[93,1], sp[92,1], sp[22,1], sp[14,1], sp[15,1], src_top], dtype=np.float64)
    height_vals = np.array([0.0] + [tb[k][1] for k in tgt_land_n] + [tb['Head'][1] + (src_top - sp[15,1])*scale], dtype=np.float64)
    assert np.all(np.diff(y_anchors)>0) and np.all(np.diff(height_vals)>0), (y_anchors,height_vals)
    depth6 = np.array([tb[k][2] for k in tgt_land_n]) - sp[src_land_i,2]*scale
    depth_vals = np.array([depth6[0], *depth6, depth6[-1]], dtype=np.float64)
    wide6 = np.array([tb[k][0] for k in tgt_land_n]) - sp[src_land_i,0]*scale
    dx_vals = np.array([wide6[0], *wide6[:3], 0.0, 0.0, 0.0, 0.0], dtype=np.float64)

    def body_warp(q):
        q = np.asarray(q, np.float64); out = np.empty_like(q)
        out[:,1] = np.interp(q[:,1], y_anchors, height_vals)
        out[:,2] = q[:,2]*scale + np.interp(q[:,1], y_anchors, depth_vals)
        dx = np.interp(q[:,1], y_anchors, dx_vals)
        out[:,0] = q[:,0]*scale + dx*np.clip(q[:,0]/0.54, -1.0, 1.0)
        arm_blend = np.interp(q[:,1], [12.5,14.4,14.9,15.5], [0.0,1.0,1.0,0.0])
        out[:,0] += wide6[3]*np.clip(q[:,0]/sp[22,0], -1.0, 1.0)*arm_blend
        return out

    def arm_segment(q, nrm, a, b, A, B, hand):
        r = b-a; u = r/np.linalg.norm(r)
        t = B-A; U = t/np.linalg.norm(t)
        R = rotation_between(u, U)
        if hand:
            out = ((q - b)*scale) @ R.T + B
            Nout = nrm @ R.T
        else:
            stretch = np.linalg.norm(t)/np.linalg.norm(r)
            M = R @ (scale*np.eye(3) + (stretch-scale)*np.outer(u,u))
            out = (q - a) @ M.T + A
            Nout = normalize_rows(nrm @ np.linalg.inv(M).T)
        return out, Nout

    base = body_warp(v)
    normals = n.copy()
    masses = get_role_masses(ids, w, canon_by_bone)
    pos = base.copy()

    # arms: raise to RE4R T-pose and align shoulder/elbow/wrist joints
    arm_stats = []
    for side,h in [('l',22),('r',58)]:
        a,b,c = sp[h], sp[h+5], sp[h+10]
        A = tb[f'{side.upper()}_UpperArm']; B = tb[f'{side.upper()}_Forearm']; C = tb[f'{side.upper()}_Hand']
        upp_role = f'{side}_arm_humerus'; low_role = f'{side}_arm_radius'; hand_roles = {f'{side}_arm_wrist'} | {r for r in FINGER_CANON if r.startswith(side+'_')}
        m_upper = masses.get(upp_role, np.zeros(len(v)))
        m_lower = masses.get(low_role, np.zeros(len(v)))
        m_hand = sum((masses.get(r, np.zeros(len(v))) for r in hand_roles), np.zeros(len(v)))
        q_up, n_up = arm_segment(v, n, a, b, A, B, False)
        q_lo, n_lo = arm_segment(v, n, b, c, B, C, False)
        # hand rigid rotation around source wrist mapped to target wrist
        R_hand = rotation_between(c-b, C-B)
        q_hand = ((v - c)*scale) @ R_hand.T + C
        n_hand = normalize_rows(n @ R_hand.T)
        pos += m_upper[:,None]*(q_up - base)
        pos += m_lower[:,None]*(q_lo - base)
        pos += m_hand[:,None]*(q_hand - base)
        normals += m_upper[:,None]*(n_up - n)
        normals += m_lower[:,None]*(n_lo - n)
        normals += m_hand[:,None]*(n_hand - n)
        arm_stats.append({'side':side,'src_joints':[a.tolist(),b.tolist(),c.tolist()],'dst_joints':[A.tolist(),B.tolist(),C.tolist()],
                          'upper_stretch':float(np.linalg.norm(B-A)/np.linalg.norm(b-a)),
                          'lower_stretch':float(np.linalg.norm(C-B)/np.linalg.norm(c-b)),
                          'vertex_mass_upper':float(m_upper.sum()),'vertex_mass_lower':float(m_lower.sum()),'vertex_mass_hand':float(m_hand.sum())})

    # head rigid transform, aligned by face bbox center (keeps the full head/hat at uniform scale)
    mat_bounds = []
    tri_mat = np.zeros(len(faces), dtype=np.int64)
    start = 0
    for m in pmx['materials']:
        cnt = int(m.get('triangleCount', 0))
        if cnt == 0:
            # pmx_node_clean material objects may not carry triangleCount; use range below
            pass
    # Build face start/end from clean PMX material face counts (inspect JSON / clean JSON)
    pm_inspect = json.loads((ROOT/'meta/warfarin_pmx_clean.json').read_text('utf-8'))
    src_mats = pm_inspect['materials']
    assert sum(m['faceCount'] for m in src_mats) == len(faces), (sum(m['faceCount'] for m in src_mats), len(faces))
    mat_ranges = {}
    cur = 0
    for m in src_mats:
        mat_ranges[m['i']] = (cur, cur+m['faceCount']); tri_mat[cur:cur+m['faceCount']] = m['i']; cur += m['faceCount']
    def mat_vertex_ids(mi):
        a,b = mat_ranges[mi]; return np.unique(faces[a:b])
    src_face_ids = np.unique(np.concatenate([mat_vertex_ids(mi) for mi in [16,13,17,18,19,20]]))
    src_face_bbox = np.array([v[src_face_ids].min(0), v[src_face_ids].max(0)])
    # target face bbox from Shu face template parsed mesh (material 脸 = the biggest face submesh)
    frm, fpm = tpl['face']
    tgt_face_pts = []
    for s in fpm.mainMeshLODList[0].visconGroupList[0].subMeshList:
        if fpm.materialNameList[s.materialIndex] in ('脸','face') or True:
            if len(s.vertexPosList) > 1000:
                tgt_face_pts.append(np.array(s.vertexPosList))
    tgt_face_V = np.concatenate(tgt_face_pts,axis=0)
    tgt_face_bbox = np.array([tgt_face_V.min(0), tgt_face_V.max(0)])
    src_face_center = (src_face_bbox[0]+src_face_bbox[1])*0.5
    tgt_face_center = (tgt_face_bbox[0]+tgt_face_bbox[1])*0.5
    head_translation = np.array([0.0, tgt_face_center[1]-src_face_center[1]*scale, tgt_face_center[2]-src_face_center[2]*scale])
    q_head = v*scale + head_translation
    m_head = masses.get('head', np.zeros(len(v)))
    pos += m_head[:,None]*(q_head - base)
    # normalise final normals
    normals = normalize_rows(normals)
    assert np.all(np.isfinite(pos)) and np.all(np.isfinite(normals))
    print('scale',scale,'src_face_bbox',src_face_bbox.tolist(),'tgt_face_bbox',tgt_face_bbox.tolist(),'head_translation',head_translation.tolist())

    # anime face normal smoothing: blend face skin normals toward a radial field from a point 3 cm behind face centroid
    smooth_normals = normals.copy()
    face_ids = mat_vertex_ids(16)
    fcenter = pos[face_ids].mean(0).copy(); fcenter[2] -= 0.03
    radial = normalize_rows(pos[face_ids] - fcenter)
    blend = 0.35
    smooth_normals[face_ids] = normalize_rows((1-blend)*normals[face_ids] + blend*radial)
    normal_shift = np.degrees(np.arccos(np.clip(np.sum(normals[face_ids]*smooth_normals[face_ids],axis=1),-1,1)))
    print('face normal smoothing: vertices',len(face_ids),'mean deg',float(normal_shift.mean()),'max deg',float(normal_shift.max()))

    # Build output meshes ------------------------------------------------------
    meta = {'scale':scale,'head_translation':head_translation.tolist(),'arm_stats':arm_stats,
            'src_face_bbox':src_face_bbox.tolist(),'tgt_face_bbox':tgt_face_bbox.tolist(),
            'face_normal_smoothing':{'blend':blend,'center':fcenter.tolist(),'mean_deg':float(normal_shift.mean()),'max_deg':float(normal_shift.max())},
            'materials':{k:{'order':[],'items':[]} for k in GROUPS},'meshes':{}}
    for kind, order in GROUPS.items():
        rm, pm = tpl[kind]
        tmpl_skel = pm.skeleton
        tname_to_idx = {b.boneName:b.boneIndex for b in tmpl_skel.boneList}
        # Build per-vertex target weights for this mesh kind
        N = len(v)
        if kind == 'body':
            # map role -> template bone name
            target_names = []
            per_vertex = []
            for i in range(N):
                acc = {}
                for j in range(4):
                    wt = w[i,j]
                    if wt <= 0: continue
                    role = canon_by_bone[int(ids[i,j])]
                    tn = CANON_TO_TEMPLATE[role]
                    if tn not in tname_to_idx: raise KeyError((kind,role,tn))
                    acc[tn] = acc.get(tn,0.0)+float(wt)
                # sort desc, keep top 4, drop tiny, renormalise
                items = sorted(acc.items(), key=lambda kv: -kv[1])[:4]
                ssum = sum(x[1] for x in items)
                items = [(k, val/ssum) for k,val in items if val/ssum > 1e-7]
                ssum = sum(x[1] for x in items)
                items = [(k,val/ssum) for k,val in items]
                per_vertex.append(items)
            weighted_names = sorted({k for it in per_vertex for k,_ in it}, key=lambda nm: tname_to_idx[nm])
        else:
            # all vertices in these materials must be 100% head-weighted
            hm = masses.get('head', np.zeros(N))
            all_ids = np.unique(np.concatenate([mat_vertex_ids(mi) for mi in order]))
            assert float(hm[all_ids].min()) > 0.999999, (kind,float(hm[all_ids].min()))
            assert 'Head' in tname_to_idx
            weighted_names = ['Head']
            per_vertex = None
        remap_slot = {nm:i for i,nm in enumerate(weighted_names)}
        tmpl_skel.weightedBones = weighted_names
        # assign per-bone AABB after weights known (we can compute from local submesh vertex data later)
        bone_bboxes = {nm: [np.array([1e9,1e9,1e9]), np.array([-1e9,-1e9,-1e9])] for nm in weighted_names}

        out_mats = []
        submeshes = []
        mesh_stats = {}
        for out_i, mi in enumerate(order):
            name, texkey = MAT_INFO[mi]
            out_mats.append(name)
            a,b = mat_ranges[mi]
            F = faces[a:b]
            vids = np.unique(F)
            k = len(vids)
            assert 0<k<=65535
            inv = np.full(N, -1, dtype=np.int64); inv[vids] = np.arange(k)
            Fl = inv[F].astype(np.int64)
            P = pos[vids]; Nn = (smooth_normals if mi==16 else normals)[vids]; UVl = uv[vids]
            # weights in remap slots
            wi = np.zeros((k,8), dtype=np.uint8)
            ww = np.zeros((k,8), dtype=np.float64)
            if kind == 'body':
                for li, old in enumerate(vids):
                    items = per_vertex[old]
                    for s_i,(nm,val) in enumerate(items):
                        slot = remap_slot[nm]; wi[li,s_i]=slot; ww[li,s_i]=val
                        bmin,bmax = bone_bboxes[nm]
                        bmin[:] = np.minimum(bmin, P[li]); bmax[:] = np.maximum(bmax, P[li])
            else:
                wi[:,0] = 0; ww[:,0] = 1.0
                bmin,bmax = bone_bboxes['Head']; bmin[:] = np.minimum(bmin,P.min(0)); bmax[:] = np.maximum(bmax,P.max(0))
            # exact validation before writing
            assert np.all(ww[:,:4].sum(1)>0.999999) and np.all(ww[:,:4].sum(1)<1.000001)
            assert ww.max()<=1.0 and ww.min()>=0.0
            tang_i8, pos_ratio = compute_tangents_i8(P, Nn, UVl, Fl)
            sub = SubMesh()
            sub.vertexPosList = P.tolist()
            sub.normalList = np.clip(Nn, -1.0, 1.0).tolist()
            sub.tangentList = tang_i8.tolist()
            sub.uvList = UVl.tolist(); sub.uv2List = []
            sub.weightIndicesList = wi; sub.weightList = ww
            sub.extraWeightIndicesList=[]; sub.extraWeightList=[]
            sub.secondaryWeightIndicesList=[]; sub.secondaryWeightList=[]
            sub.colorList=[]; sub.blendShapeList=[]
            sub.faceList = Fl.tolist()
            sub.materialIndex = out_i; sub.subMeshIndex = out_i; sub.meshVertexOffset = 0
            sub.isReusedMesh = False; sub.linkedSubMesh = None
            submesh_stats = {'materialIndex':mi,'name':name,'textureKey':texkey,'vertices':int(k),'triangles':int(len(Fl)),'maxWeightSlot':4,'tangentPositiveRatio':pos_ratio,
                             'bounds':[P.min(0).tolist(),P.max(0).tolist()],'faceNormalsSmoothed':bool(mi==16)}
            submeshes.append(sub); mesh_stats[name]=submesh_stats
            meta['materials'][kind]['order'].append(name); meta['materials'][kind]['items'].append({'sourceIndex':mi,'name':name,'textureKey':texkey,'textureRel':f'_Chainsaw/Character/ch/Warfarin/Warfarin_{texkey}.tex'})
        # assign bboxes to parsed bones
        for nm in weighted_names:
            pbone = next(b for b in tmpl_skel.boneList if b.boneName==nm)
            bb = pbone.boundingBox
            if bb is None: bb = AABB()
            bmin,bmax = bone_bboxes[nm]
            if not np.all(np.isfinite(bmin)): bmin,bmax = np.zeros(3),np.zeros(3)
            bb.min.x, bb.min.y, bb.min.z = [float(x) for x in bmin]
            bb.max.x, bb.max.y, bb.max.z = [float(x) for x in bmax]
            pbone.boundingBox = bb
        # rebuild ParsedREMesh container
        pm.skeleton = tmpl_skel
        pm.materialNameList = out_mats
        pm.shadowMeshLinkedLODList = []
        pm.bufferHasUV2 = False; pm.bufferHasColor = False; pm.bufferHasIntFaces = False
        pm.bufferHasExtraWeight = False; pm.bufferHasSecondaryWeight = False
        pm.bufferHasPosition = True; pm.bufferHasNorTan = True; pm.bufferHasUV = True; pm.bufferHasWeight = True
        lod = LODLevel(); lod.lodDistance = 0.0
        vg = VisconGroup(); vg.visconGroupNum = 0; vg.subMeshList = submeshes
        lod.visconGroupList = [vg]; pm.mainMeshLODList = [lod]
        all_P = np.concatenate([np.array(s.vertexPosList) for s in submeshes],axis=0)
        bb = AABB()
        bb.min.x,bb.min.y,bb.min.z = [float(x) for x in all_P.min(0)]
        bb.max.x,bb.max.y,bb.max.z = [float(x) for x in all_P.max(0)]
        pm.boundingBox = bb
        sp_ = Sphere(); c = (all_P.min(0)+all_P.max(0))*0.5
        sp_.x,sp_.y,sp_.z,sp_.r = float(c[0]),float(c[1]),float(c[2]),float(np.max(np.linalg.norm(all_P-c,axis=1)))
        pm.boundingSphere = sp_
        out_mesh = ParsedREMeshToREMesh(pm, MESH_VER)
        outdir = OUT_DIRS[kind]; outdir.mkdir(parents=True, exist_ok=True)
        outp = outdir / f'cha000_{ {"body":"00","face":"10","hair":"20"}[kind] }.mesh.221108797'
        writeREMesh(out_mesh, str(outp))
        blob = outp.read_bytes()
        meta['meshes'][kind] = {'file':str(outp),'bytes':len(blob),'sha256':sha(blob),'materialCount':len(out_mats),'vertices':int(sum(x['vertices'] for x in mesh_stats.values())),
                                'triangles':int(sum(x['triangles'] for x in mesh_stats.values())),'weightedBones':weighted_names,'submeshes':mesh_stats}
        print('WROTE',kind,outp,len(blob),'mats',out_mats,'verts',meta['meshes'][kind]['vertices'],'tris',meta['meshes'][kind]['triangles'],'weighted bones',len(weighted_names))

    # Extra reports
    meta['finger_mapping'] = [{'sourceIndex':r[0],'sourceName':r[1],'canonical':r[2],'targetBone':r[3],'weightedVertices':r[4],'weightSum':r[5]} for r in finger_rows]
    meta['folded_finger_tip_bones'] = [{'sourceIndex':r[0],'sourceName':r[1],'canonical':r[2],'targetBone':r[3],'weightedVertices':r[4],'weightSum':r[5]} for r in finger_tip_folds]
    meta['weighted_source_bone_count'] = len(weighted_bones)
    meta['source_mesh'] = {'sha256':sha(Path(r'D:\re6test\warfarin\extracted\Warfarin\Warfarin.pmx').read_bytes()),
                           'vertexCount':int(len(v)),'triangleCount':int(len(faces)),'boundsSourceSpace':[v.min(0).tolist(),v.max(0).tolist()],
                           'boundsFinal':[pos.min(0).tolist(),pos.max(0).tolist()]}
    np.savez(ROOT/'work/geometry_processed.npz', pos=pos, normals=normals, smooth_normals=smooth_normals, uv=uv, faces=faces, ids=ids, w=w)
    (ROOT/'meta/mesh_build_report.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),'utf-8')
    print('BUILD OK')

if __name__ == '__main__':
    main()
