# SPDX-License-Identifier: GPL-2.0-or-later
"""Czytanie statkow KSP (.craft) bez uruchamiania gry. Tylko numpy, bez bpy."""
import json
import math
import os
import re

import numpy as np

from .mu import Mu, MuMesh, MuSkinnedMeshRenderer

CACHE_VERSION = 8
MODULES = {
    "ModulePartVariants", "ModuleB9PartSwitch", "ModuleJettison", "ModuleBdbJettison",
    "FSmeshSwitch", "BDFSmeshSwitch", "TweakScale", "ModuleAnimateGeneric",
    "ModuleAnimateGenericExtra", "BDFSanimateGeneric", "ModuleDeployableSolarPanel",
    "ModuleDeployableAntenna", "ModuleDeployableRadiator", "ModuleDeployablePart",
    "ModuleParachute", "RealChuteModule", "RealChuteFAR", "ModuleProceduralFairing",
    "ProceduralFairingSide", "LaunchClamp", "ModuleDecouple", "ModuleAnchoredDecoupler",
    "ModuleBdbDecouplerAnimation", "BDAnimatedDec", "ProceduralFairingDecoupler",
    "ModuleWheelDeployment", "KSPWheelDeployment", "ProceduralPart",
    "WingProcedural", "FlagDecal", "ModuleConformalFlag", "ModuleConformalDecal",
}
DEPLOYABLE = ("ModuleDeployableSolarPanel", "ModuleDeployableAntenna",
              "ModuleDeployableRadiator", "ModuleDeployablePart")
ANIMGEN = ("ModuleAnimateGeneric", "ModuleAnimateGenericExtra", "BDFSanimateGeneric")
DECOUPLERS = ("ModuleDecouple", "ModuleAnchoredDecoupler", "BDAnimatedDec",
              "ModuleBdbDecouplerAnimation", "ProceduralFairingDecoupler")


# ---------------------------------------------------------------- pliki cfg
def parse_cfg(path):
    root = ["ROOT", [], []]
    stack = [root]
    pend = ""
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            if s == "{":
                n = [pend, [], []]
                stack[-1][2].append(n)
                stack.append(n)
                pend = ""
            elif s == "}":
                if len(stack) > 1:
                    stack.pop()
                pend = ""
            elif "=" in s:
                k, v = s.split("=", 1)
                stack[-1][1].append([k.strip(), v.strip()])
                pend = ""
            else:
                pend = s
    return root


def val(node, key, default=None):
    for k, v in node[1]:
        if k == key:
            return v
    return default


def vals(node, key):
    return [v for k, v in node[1] if k == key]


def nodes(node, name):
    return [n for n in node[2] if n[0] == name]


def modules(node, *names):
    return [n for n in node[2] if n[0] == "MODULE" and val(n, "name") in names]


def fnum(s, default=0.0):
    try:
        return float(re.split(r"[;,\s]", str(s).strip())[0].rstrip("m"))
    except (ValueError, IndexError):
        return default


def fvec(s, default=(0.0, 0.0, 0.0)):
    if s is None:
        return tuple(default)
    p = [x for x in re.split(r"[,\s()]+", s) if x]
    try:
        return tuple(float(x) for x in p)
    except ValueError:
        return tuple(default)


def truthy(s):
    return str(s).strip().lower() == "true"


# ---------------------------------------------------------------- macierze (uklad Blendera)
def quat_mat(q):
    w, x, y, z = q
    n = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    w, x, y, z = w / n, x / n, y / n, z / n
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def trs(loc=(0, 0, 0), quat=(1, 0, 0, 0), scale=(1, 1, 1)):
    m = np.eye(4)
    m[:3, :3] = quat_mat(quat) * np.asarray(scale, float)[None, :3]
    m[:3, 3] = loc
    return m


def u2b(v):
    return (v[0], v[2], v[1])


def uq2b(q):  # unity xyzw -> blender wxyz
    return (q[3], -q[0], -q[2], -q[1])


def qmul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw)


def euler_unity(e):
    """Unity: kolejnosc Z, X, Y (q = qy*qx*qz), stopnie -> kwaternion Blendera."""
    x, y, z = (math.radians(a) / 2 for a in e)
    # wprost w ukladzie unity (algebra kwaternionow taka sama), potem zamiana
    qx = (math.cos(x), math.sin(x), 0, 0)
    qy = (math.cos(y), 0, math.sin(y), 0)
    qz = (math.cos(z), 0, 0, math.sin(z))
    q = qmul(qmul(qy, qx), qz)
    return uq2b((q[1], q[2], q[3], q[0]))


# ---------------------------------------------------------------- baza czesci
class PartDB:
    def __init__(self, gamedata, cache_dir=None, log=print):
        self.root = gamedata
        self.log = log
        self.parts = {}
        self._mu = {}
        self._dirs = {}
        cc = os.path.join(gamedata, "ModuleManager.ConfigCache")
        if not os.path.isfile(cc):
            raise FileNotFoundError(
                "Brak GameData/ModuleManager.ConfigCache - uruchom KSP raz do menu glownego.")
        stamp = [CACHE_VERSION, os.path.getmtime(cc), os.path.getsize(cc)]
        cf = os.path.join(cache_dir, "czesci.json") if cache_dir else None
        if cf and os.path.isfile(cf):
            try:
                with open(cf, encoding="utf-8") as fh:
                    d = json.load(fh)
                if d["stamp"] == stamp:
                    self.parts = d["parts"]
                    return
            except (ValueError, KeyError, OSError):
                pass
        log("Czytam baze czesci KSP (tylko za pierwszym razem)...")
        self._build(cc)
        if cf:
            os.makedirs(cache_dir, exist_ok=True)
            with open(cf, "w", encoding="utf-8") as fh:
                json.dump({"stamp": stamp, "parts": self.parts}, fh)

    def _build(self, path):
        for u in parse_cfg(path)[2]:
            url = val(u, "parentUrl", "")
            for p in u[2]:
                if p[0] != "PART":
                    continue
                keep = [[k, v] for k, v in p[1]
                        if k in ("name", "title", "mesh", "scale", "rescaleFactor", "category")
                        or k.startswith("node_stack")]
                sub = nodes(p, "MODEL") + nodes(p, "NODE") + [m for m in nodes(p, "MODULE") if val(m, "name") in MODULES]
                name = val(p, "name", "").replace("_", ".")
                # nazwy bywaja powtorzone w kilku modach: gra uzywa pierwszej
                self.parts.setdefault(name, []).append([url, ["PART", keep, sub]])

    def pick(self, name, craft_part=None):
        d = self.parts[name]
        if len(d) == 1:
            return d[0]
        used = {a.split(",")[0].strip() for a in vals(craft_part, "attN")} if craft_part else set()

        def missing(x):
            have = {k[11:] for k, _ in x[1][1] if k.startswith("node_stack_")}
            have |= {val(n, "name") for n in nodes(x[1], "NODE")}
            lost = any(not os.path.isfile(self.model_path(val(m, "model", "")))
                       for m in nodes(x[1], "MODEL"))
            return (lost, len(used - have))
        return min(d, key=missing)      # min() zostawia pierwsza przy remisie

    def model_path(self, url):
        return os.path.join(self.root, *url.replace("\\", "/").split("/")) + ".mu"

    def load_mu(self, path):
        if path in self._mu:
            return self._mu[path]
        mu = Mu()
        try:
            ok = mu.read(path)
        except Exception as e:  # uszkodzony / nietypowy plik
            self.log("! nie moge wczytac %s: %s" % (os.path.basename(path), e))
            ok = None
        self._mu[path] = mu if ok else None
        return self._mu[path]

    def part_models(self, url, cfg):
        """-> lista (sciezka .mu, macierz)"""
        out = []
        for m in nodes(cfg, "MODEL"):
            mat = trs(u2b(fvec(val(m, "position"))), euler_unity(fvec(val(m, "rotation"))),
                      u2b(fvec(val(m, "scale"), (1, 1, 1))))
            out.append((self.model_path(val(m, "model", "")), mat))
        if not out:
            d = os.path.dirname(url.replace("\\", "/"))
            full = os.path.join(self.root, *d.split("/"))
            if full not in self._dirs:
                try:
                    self._dirs[full] = sorted(f for f in os.listdir(full) if f.lower().endswith(".mu"))
                except OSError:
                    self._dirs[full] = []
            fs = self._dirs[full]
            want = (val(cfg, "mesh") or "").lower()
            pick = next((f for f in fs if f.lower() == want), fs[0] if fs else None)
            if pick:
                out.append((os.path.join(full, pick), np.eye(4)))
        return out


# ---------------------------------------------------------------- animacje
def clip_pose(mu, clip_name, t):
    """Zwraca {sciezka: {wlasciwosc: wartosc}} dla czasu t (0..1)."""
    memo = mu.__dict__.setdefault("np_pose", {})
    if (clip_name, t) in memo:
        return memo[(clip_name, t)]
    pose = memo[(clip_name, t)] = {}

    def walk(o, base):
        an = getattr(o, "animation", None)
        if an:
            for c in an.clips:
                if clip_name and c.name.strip().lower() != clip_name.strip().lower():
                    continue
                end = max((k.time for cu in c.curves for k in cu.keys), default=0.0)
                for cu in c.curves:
                    if not cu.keys:
                        continue
                    x = np.array([k.time for k in cu.keys])
                    y = np.array([k.value for k in cu.keys])
                    p = base + ([q for q in cu.path.split("/") if q])
                    pose.setdefault("/".join(p), {})[cu.property] = float(np.interp(t * end, x, y))
        for ch in o.children:
            walk(ch, base + [ch.transform.name])
    walk(mu.obj, [])
    return pose


STEPS = 10


def moving_clips(mu):
    """Nazwy klipow, ktore ruszaja geometria (nie sama emisja swiatla itp.)."""
    out = []

    def walk(o):
        for c in getattr(getattr(o, "animation", None), "clips", []):
            for cu in c.curves:
                if cu.property.startswith(("m_Local", "localEuler")) and len(cu.keys) > 1:
                    ys = [k.value for k in cu.keys]
                    if max(ys) - min(ys) > 1e-5:
                        out.append(c.name)
                        break
        for ch in o.children:
            walk(ch)
    walk(mu.obj)
    return list(dict.fromkeys(out))


def apply_pose(tr, props):
    loc = list(tr.localPosition)            # juz w ukladzie Blendera
    q = tr.localRotation                    # wxyz blender
    uq = [-q[1], -q[3], -q[2], q[0]]        # unity xyzw
    sc = list(tr.localScale)
    ax = {"x": 0, "y": 2, "z": 1}
    rot = False
    eul = None
    for k, v in props.items():
        a = k[-1]
        if k.startswith("m_LocalPosition"):
            loc[ax[a]] = v
        elif k.startswith("m_LocalScale"):
            sc[ax[a]] = v
        elif k.startswith("m_LocalRotation"):
            uq["xyzw".index(a)] = v
            rot = True
        elif k.startswith("localEulerAngles") and a in "xyz":
            eul = eul or [0, 0, 0]
            eul["xyz".index(a)] = v
    if rot:
        q = uq2b(uq)
    if eul:
        q = euler_unity(eul)
    return loc, q, sc


# ---------------------------------------------------------------- jedna czesc
def index_of(mods, m):
    same = [x for x in mods if val(x, "name") == val(m, "name")]
    return next(i for i, x in enumerate(same) if x is m)


def craft_module(craft_part, cfgm, cfg_mods, key=None):
    """Odpowiednik modulu z cfg w pliku .craft."""
    name = val(cfgm, "name")
    cs = modules(craft_part, name)
    if key:
        kid = val(cfgm, key)
        hit = [c for c in cs if val(c, key) == kid]
        if hit:
            return hit[0]
    i = index_of(cfg_mods, cfgm)
    return cs[i] if i < len(cs) else None


def split_names(s, sep=","):
    return [x.strip() for x in (s or "").split(sep) if x.strip()]


BAD_SHADER = ("particle", "depthmask", "depth mask", "additive")
BAD_NAME = re.compile(r"(^fx|flare|glow$|plume|^flag|flagtransform|shadow_?plane|_?collider$|busted|^damaged|depthmask|depth_mask)", re.I)


class PartBuilder:
    def __init__(self, db, solar="craft"):
        self.db = db
        self.solar = solar   # craft / open / closed
        self.notes = []

    def visibility(self, cp, cfg, attached):
        """-> (ukryte nazwy, {nazwa: przesuniecie}, [(klip, czas)])"""
        hide, show, offs, clips = set(), set(), {}, []
        cmods = nodes(cfg, "MODULE")
        for m in cmods:
            n = val(m, "name")
            if n == "ModulePartVariants":
                c = craft_module(cp, m, cmods)
                vs = nodes(m, "VARIANT")
                cur = (c and (val(c, "selectedVariant") or val(c, "currentVariant"))) \
                    or val(cp, "moduleVariantName") or val(m, "baseVariant")
                pick = next((v for v in vs if val(v, "name") == cur), vs[0] if vs else None)
                for g in (nodes(pick, "GAMEOBJECTS") if pick else []):
                    for k, v in g[1]:
                        (show if truthy(v) else hide).add(k)
                        (hide if truthy(v) else show).discard(k)
            elif n == "ModuleB9PartSwitch":
                c = craft_module(cp, m, cmods, "moduleID")
                st = nodes(m, "SUBTYPE")
                cur = c and val(c, "currentSubtype")
                pick = next((s for s in st if val(s, "name") == cur), st[0] if st else None)
                al = {t for s in st for v in vals(s, "transform") for t in split_names(v)}
                on = {t for v in (vals(pick, "transform") if pick else []) for t in split_names(v)}
                hide |= al - on
                for t in (nodes(pick, "TRANSFORM") if pick else []):
                    offs[val(t, "name", "")] = (
                        u2b(fvec(val(t, "positionOffset"))),
                        euler_unity(fvec(val(t, "rotationOffset"))),
                        self._sc(val(t, "scaleOffset")))
            elif n in ("FSmeshSwitch", "BDFSmeshSwitch"):
                c = craft_module(cp, m, cmods, "moduleID")
                groups = [split_names(x) for x in (val(m, "objects") or "").split(";")]
                i = int(fnum(val(c, "selectedObject"), 0)) if c else 0
                on = set(groups[i]) if 0 <= i < len(groups) else set()
                hide |= {x for g in groups for x in g} - on
            elif n == "ModuleJettison":
                c = craft_module(cp, m, cmods)
                names = split_names(val(m, "jettisonName"))
                act = c and val(c, "activejettisonName")
                keep = split_names(act) if act else names[:1]
                node = val(m, "bottomNodeName") or "bottom"
                gone = c and (truthy(val(c, "isJettisoned")) or truthy(val(c, "shroudHideOverride")))
                if truthy(val(m, "isFairing", "false")):
                    gone = (c and truthy(val(c, "shroudHideOverride"))) or node not in attached
                hide |= set(names) if gone else set(names) - set(keep)
            elif n == "ModuleBdbJettison":
                c = craft_module(cp, m, cmods)
                if c and truthy(val(c, "isJettisoned")):
                    hide |= set(split_names(val(m, "jettisonName")))
            elif n == "ModuleParachute":
                hide |= set(split_names(val(m, "canopyName")))
            elif n in ("RealChuteModule", "RealChuteFAR"):
                for pn in [m] + nodes(m, "PARACHUTE"):
                    hide |= set(split_names(val(pn, "parachuteName")))
            elif n in DEPLOYABLE:
                c = craft_module(cp, m, cmods)
                ext = c is not None and val(c, "deployState", "") == "EXTENDED"
                if n != "ModuleDeployableRadiator" or self.solar != "craft":
                    ext = {"craft": ext, "open": True, "closed": False}[self.solar]
                if val(m, "animationName"):
                    clips.append((val(m, "animationName"), 1.0 if ext else 0.0))
            elif n in ("ModuleWheelDeployment", "KSPWheelDeployment"):
                c = craft_module(cp, m, cmods)
                an = val(m, "animationStateName") or val(m, "animationName")
                if an and c:
                    st = (val(c, "stateString") or val(c, "persistentState") or "").upper()
                    down = st.startswith("DEPLOY") or st.startswith("EXTEND")
                    t = fnum(val(m, "deployedPosition"), 1.0) if down else fnum(val(m, "retractedPosition"), 0.0)
                    if truthy(val(m, "invertAnimation", "false")):
                        t = 1.0 - t
                    if st:
                        clips.append((an, min(max(t, 0.0), 1.0)))
            elif n in ANIMGEN:
                c = craft_module(cp, m, cmods)
                if val(m, "animationName"):
                    t = fnum(val(c, "animTime"), 0.0) if c else 0.0
                    clips.append((val(m, "animationName"), min(max(t, 0.0), 1.0)))
        return hide - show, offs, clips

    @staticmethod
    def _sc(s):
        v = fvec(s, (1, 1, 1))
        return u2b(v) if len(v) == 3 else (v[0],) * 3

    def build(self, cp, name, attached):
        """-> (V, F, ruchy) w lokalnym ukladzie czesci, metry.
        V to poza z wszystkimi ruchami na 0; ruchy = [{name, value, keys: [V przy 10%, 20% .. 100%]}]"""
        db = self.db
        url, cfg = db.pick(name, cp)
        k = fnum(val(cfg, "rescaleFactor"), 1.25)  # pole "scale" dotyczy tylko wezlow
        for t in modules(cp, "TweakScale"):
            a, b = fnum(val(t, "currentScale"), 0), fnum(val(t, "defaultScale"), 0)
            if a > 0 and b > 0:
                k *= a / b
        hide, offs, clips = self.visibility(cp, cfg, attached)
        S = np.diag([k, k, k, 1.0])
        mus = []
        for path, mat in db.part_models(url, cfg):
            mu = db.load_mu(path)
            if mu is None:
                self.notes.append("%s: brak modelu %s" % (name, os.path.basename(path)))
            else:
                mus.append((mu, S @ mat))
        pv = self.procedural(cp, cfg, k, name)

        def geom(times):
            V, F, off = [], [], 0
            for mu, base in mus:
                for v, f in self.meshes(mu, base, hide, offs, list(times.items())):
                    V.append(v)
                    F.append(f + off)
                    off += len(v)
            if pv is not None:
                V.append(pv[0])
                F.append(pv[1] + off)
            if not V:
                return np.zeros((0, 3)), np.zeros((0, 3), int)
            return np.concatenate(V), np.concatenate(F)
        names = {}
        for mu, _ in mus:
            for c in moving_clips(mu):
                names.setdefault(c.lower(), c)
        state = {c.strip().lower(): t for c, t in clips}
        known = {c: 0.0 for c in names if c in state}
        V, F = geom(known)
        moves = []
        size = float(np.ptp(V, 0).max()) if len(V) else 0.0
        for c in sorted(names, key=lambda c: c not in state)[:8]:
            keys = []
            for i in range(1, STEPS + 1):
                keys.append(geom({**known, c: i / STEPS})[0])
                if i == 1 and STEPS > 1:        # szybki test: czy cos sie w ogole rusza
                    end = geom({**known, c: 1.0})[0]
                    mid = geom({**known, c: 0.5})[0]
                    if max(np.abs(end - V).max(initial=0), np.abs(mid - V).max(initial=0)) < 0.002 * size:
                        keys = []
                        break
            if keys:
                moves.append({"name": names[c], "value": state.get(c, 0.0), "keys": keys})
        return V, F, moves

    def meshes(self, mu, base, hide, offs, clips):
        pose = {}
        for c, t in clips:
            for p, pr in clip_pose(mu, c, t).items():
                pose.setdefault(p, {}).update(pr)
        world, rest, skins, out = {}, {}, [], []

        def visible(o, mats, mesh_name):
            for i in mats[:1]:
                if i < len(mu.materials):
                    sh = str(getattr(mu.materials[i], "shaderName", "")).lower()
                    if any(b in sh for b in BAD_SHADER):
                        return False
            return not BAD_NAME.search(mesh_name)

        def walk(o, parent, rparent, path, root):
            tr = o.transform
            nm = tr.name
            if not root and nm in hide:
                return
            tl = getattr(o, "tag_and_layer", None)
            if tl is not None and (tl.tag or "").startswith("Icon_Only"):
                return
            loc, q, sc = tr.localPosition, tr.localRotation, tr.localScale
            r = trs(loc, q, sc)
            if path in pose:
                loc, q, sc = apply_pose(tr, pose[path])
            m = trs(loc, q, sc)
            if root:   # KSP zeruje polozenie korzenia modelu
                m = trs((0, 0, 0), (1, 0, 0, 0), sc)
                r = m
            if nm in offs:
                m = m @ trs(*offs[nm])
            w, rw = parent @ m, rparent @ r
            world[nm], rest[nm] = w, rw
            mesh = getattr(o, "shared_mesh", None)
            rend = getattr(o, "renderer", None)
            if mesh is not None and rend is not None and mesh.verts and visible(o, rend.materials, nm):
                out.append(self._geom(mesh, w))
            sk = getattr(o, "skinned_mesh_renderer", None)
            if sk is not None and sk.mesh.verts and visible(o, sk.materials, nm):
                skins.append((sk, w, rw))
            for ch in o.children:
                p = (path + "/" if path else "") + ch.transform.name
                walk(ch, w, rw, p, False)
        walk(mu.obj, base, base, "", True)
        for sk, w, rw in skins:
            out.append(self._skin(sk, w, rw, world, rest))
        return [x for x in out if x is not None]

    @staticmethod
    def _verts(mesh):
        if not hasattr(mesh, "np_v"):
            mesh.np_v = np.asarray(mesh.verts, float)
        return mesh.np_v

    def _tris(self, mesh):
        if not hasattr(mesh, "np_f"):
            mesh.np_f = self._tris_(mesh)
        return mesh.np_f

    @staticmethod
    def _tris_(mesh):
        t = [np.asarray(s, int).reshape(-1, 3) for s in mesh.submeshes if len(s)]
        return np.concatenate(t) if t else np.zeros((0, 3), int)

    def _geom(self, mesh, w):
        f = self._tris(mesh)       # liczba wierzcholkow nie moze zalezec od pozy
        if not len(f):
            return None
        if np.linalg.det(w[:3, :3]) < 0:
            f = f[:, ::-1]
        return self._verts(mesh) @ w[:3, :3].T + w[:3, 3], f

    def _skin(self, sk, w, _rw, world, _rest):
        """Siatka ze szkieletem: suma wag * (kosc @ bindpose) @ wierzcholek."""
        me = sk.mesh
        f = self._tris(me)
        v = self._verts(me)
        n = min(len(sk.bones), len(me.bindPoses))
        if not len(f):
            return None
        if not n or len(me.boneWeights) != len(v):
            return self._geom(me, w)
        yz = np.eye(4)[[0, 2, 1, 3]]
        D = np.array([world.get(b.split("/")[-1], w) @ yz @ np.array(bp, float).reshape(4, 4) @ yz
                      for b, bp in zip(sk.bones[:n], me.bindPoses[:n])])
        if not hasattr(me, "np_w"):
            me.np_w = (np.array([bw.indices for bw in me.boneWeights]),
                       np.array([bw.weights for bw in me.boneWeights], float))
        idx, wt = me.np_w[0].clip(0, n - 1), me.np_w[1]
        s = wt.sum(1, keepdims=True)
        wt = np.where(s > 0, wt / np.where(s > 0, s, 1), 0.25)
        M = (D[idx] * wt[:, :, None, None]).sum(1)
        return np.einsum("nij,nj->ni", M[:, :3, :3], v) + M[:, :3, 3], f

    # ------------------------------------------------ czesci proceduralne
    def procedural(self, cp, cfg, k, name):
        for m in modules(cp, "ModuleProceduralFairing"):
            xs = sorted((fnum(val(x, "h")), fnum(val(x, "r"))) for x in nodes(m, "XSECTION"))
            if len(xs) > 1:
                cm = modules(cfg, "ModuleProceduralFairing")
                piv = fvec(val(cm[0], "pivot")) if cm else (0, 0, 0)
                ax = fvec(val(cm[0], "axis"), (0, 1, 0)) if cm else (0, 1, 0)
                sg = -1 if ax[1] < 0 else 1
                return revolve([(piv[1] + sg * h, r) for h, r in xs], 48)
        for m in modules(cp, "ProceduralFairingSide"):
            return fairing_side(m)
        for m in modules(cp, "ProceduralPart"):
            r = proc_tank(m)
            if r is not None:
                return r
        if modules(cfg, "ProceduralPart", "WingProcedural"):
            self.notes.append("%s: ksztalt proceduralny, pominieto (uzyj eksportu z gry)" % name)
        return None


def revolve(prof, n):
    a = np.arange(n) * 2 * np.pi / n
    ring = np.stack([np.cos(a), np.sin(a)], 1)
    V = np.concatenate([np.column_stack([ring * max(r, 1e-4), np.full(n, h)]) for h, r in prof])
    F = []
    j = np.arange(n)
    j2 = (j + 1) % n
    for i in range(len(prof) - 1):
        A, B = i * n, (i + 1) * n
        F += [np.stack([A + j, A + j2, B + j2], 1), np.stack([A + j, B + j2, B + j], 1)]
    F = np.concatenate(F)
    return V, F


def bez(p0, p1, p2, p3, t):
    return ((1 - t) ** 3)[:, None] * p0 + (3 * t * (1 - t) ** 2)[:, None] * p1 \
        + (3 * t * t * (1 - t))[:, None] * p2 + (t ** 3)[:, None] * p3


def fairing_side(m):
    """Procedural Fairings: polowka oslony na podstawie zapisanych krzywych."""
    f = lambda k, d=0.0: fnum(val(m, k), d)
    base, mx, cs, ce = f("baseRad"), f("maxRad"), f("cylStart"), f("cylEnd")
    th = f("sideThickness", 0.05)
    top, inl = f("topRad"), f("inlineHeight")
    nb, nn = max(int(f("baseConeSegments", 7)), 1), max(int(f("noseConeSegments", 11)), 1)
    if mx <= 0:
        return None
    pts = []
    if base > 0 and cs > 0 and abs(mx - base) > 1e-3:
        t = np.linspace(0, 1, nb + 1)
        c = bez(np.array([0, 0.]), np.array([f("baseCurveStartX"), f("baseCurveStartY")]),
                np.array([f("baseCurveEndX", 1), f("baseCurveEndY", 1)]), np.array([1, 1.]), t)
        pts += [(cs * y, base + (mx - base) * x) for x, y in c]
    else:
        pts += [(0.0, mx), (cs, mx)]
    pts.append((ce, mx))
    if inl > 0:
        pts.append((inl, top or mx))
    else:
        t = np.linspace(0, 1, nn + 1)
        c = bez(np.array([0, 0.]), np.array([f("noseCurveStartX"), f("noseCurveStartY")]),
                np.array([f("noseCurveEndX", 1), f("noseCurveEndY", 1)]), np.array([1, 1.]), t)
        H = f("noseHeightRatio", 2) * mx
        pts += [(ce + H * x, mx * (1 - y)) for x, y in c]
    parts = max(int(f("numSideParts", 2)), 1)
    n = max(int(f("numSegs", 12)), 6)
    a = np.linspace(-np.pi / parts, np.pi / parts, n + 1)
    P = np.array(pts)
    V, F = [], []
    for r_off in (th, 0.0):
        for h, r in P:
            rr = max(r + r_off, 1e-4)
            V.append(np.column_stack([rr * np.cos(a), rr * np.sin(a), np.full(n + 1, h)]))
    V = np.concatenate(V)
    L, W = len(P), n + 1
    for s in (0, 1):
        for i in range(L - 1):
            A = s * L * W + i * W
            j = np.arange(n)
            q = [np.stack([A + j, A + j + 1, A + j + 1 + W], 1), np.stack([A + j, A + j + 1 + W, A + j + W], 1)]
            F += [x[:, ::-1] for x in q] if s else q
    mp = u2b(fvec(val(m, "meshPos")))
    V = V + np.array(mp)
    return V, np.concatenate(F)


def proc_tank(m):
    shape = val(m, "shapeName", "")
    for s in nodes(m, "SHAPE"):
        if val(s, "name") and shape and shape not in (val(s, "shapeName"), val(s, "displayName"), val(s, "name")):
            continue
        L = fnum(val(s, "length"))
        d = fnum(val(s, "diameter"))
        t, b = fnum(val(s, "topDiameter"), d), fnum(val(s, "bottomDiameter"), d)
        if L > 0 and max(t, b) > 0:
            return revolve([(-L / 2, 0), (-L / 2, b / 2), (L / 2, t / 2), (L / 2, 0)], 48)
    return None


# ---------------------------------------------------------------- caly statek
def craft_size(path):
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        for i, line in enumerate(fh):
            if line.startswith("size"):
                return fvec(line.split("=", 1)[1])
            if i > 40:
                break
    return None


def is_pad(db, name):
    url, cfg = db.pick(name)
    u = url.replace("\\", "/")
    return u.startswith(("ModularLaunchPads/", "AB_Launchers/")) or bool(modules(cfg, "LaunchClamp"))


def placed(B, p, name):
    """Geometria czesci na swoim miejscu w statku."""
    att = {a.split(",")[0].strip() for a in vals(p, "attN")
           if "," in a and not a.split(",")[1].strip().lower().startswith("null")}
    v, f, moves = B.build(p, name, att)
    if len(f):
        w = trs(u2b(fvec(val(p, "pos"))), uq2b(fvec(val(p, "rot"), (0, 0, 0, 1))))

        def put(x):
            return x @ w[:3, :3].T + w[:3, 3]
        v = put(v)
        for m in moves:
            m["keys"] = [put(x) for x in m["keys"]]
    return v, f, moves


def posed(part, values=None):
    """Wierzcholki czesci w pozie z zapisu (albo podanej {ruch: 0..1})."""
    v = part["verts"].copy()
    for m in part["moves"]:
        t = (values or {}).get(m["name"], m["value"]) * STEPS
        for i, k in enumerate(m["keys"], 1):
            h = max(0.0, 1 - abs(t - i))
            if h:
                v += h * (k - part["verts"])
    return v


def load_craft(path, db, solar="craft", skip_pad=True, progress=None):
    """-> slownik: name, parts[{name,title,verts,faces,stage}], notes, size"""
    root = parse_cfg(path)
    cps = nodes(root, "PART")
    B = PartBuilder(db, solar)
    ids = [val(p, "part", "") for p in cps]
    idx = {i: n for n, i in enumerate(ids)}
    # segmenty: rozciecie drzewa na rozdzielaczach
    seg = [None] * len(cps)
    parent = [None] * len(cps)
    for i, p in enumerate(cps):
        for l in vals(p, "link"):
            if l in idx:
                parent[idx[l]] = i
    nseg = 0
    out = []

    def dec(i):
        nm = ids[i].rsplit("_", 1)[0]
        return nm in db.parts and bool(modules(db.pick(nm, cps[i])[1], *DECOUPLERS))
    order = [i for i in range(len(cps)) if parent[i] is None]
    j = 0
    kids = {}
    for i, pa in enumerate(parent):
        kids.setdefault(pa, []).append(i)
    while j < len(order):
        i = order[j]
        pa = parent[i]
        if pa is None or dec(i) or (dec(pa) and not dec(i)):
            seg[i] = nseg
            nseg += 1
        else:
            seg[i] = seg[pa]
        order += kids.get(i, [])
        j += 1
    for i, p in enumerate(cps):
        name = ids[i].rsplit("_", 1)[0]
        if progress:
            progress(i, len(cps), name)
        if name not in db.parts:
            B.notes.append("%s: nie ma takiej czesci w GameData" % name)
            continue
        if skip_pad and is_pad(db, name):
            continue
        v, f, moves = placed(B, p, name)
        if not len(f):
            continue
        out.append({"id": ids[i], "name": name, "title": val(db.pick(name, p)[1], "title") or name,
                    "verts": v, "faces": f, "moves": moves, "seg": seg[i] or 0})
    return {"name": val(root, "ship", os.path.basename(path)[:-6]), "parts": out,
            "notes": sorted(set(B.notes)), "size": craft_size(path), "total": len(cps)}
