# SPDX-License-Identifier: GPL-2.0-or-later
"""Z dziurawych siatek gry robi pelna, szczelna bryle do druku (jednostki: mm)."""
import bpy
import numpy as np


def _tree(name, build):
    g = bpy.data.node_groups.new(name, "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gi, go = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput")

    def node(t, _set=None, **inp):
        n = g.nodes.new(t)
        for k, v in (_set or {}).items():
            setattr(n, k, v)
        for k, v in inp.items():
            s = n.inputs[k.replace("_", " ")]
            if isinstance(v, bpy.types.NodeSocket):
                g.links.new(v, s)
            else:
                s.default_value = v
        return n
    g.links.new(build(node, gi.outputs[0]), go.inputs[0])
    return g


def _to_mesh(V, F, name="ksp_tmp"):
    me = bpy.data.meshes.new(name)
    V = np.asarray(V, np.float32)
    F = np.asarray(F, np.int32)
    me.vertices.add(len(V))
    me.vertices.foreach_set("co", V.ravel())
    me.loops.add(F.size)
    me.loops.foreach_set("vertex_index", F.ravel())
    me.polygons.add(len(F))
    me.polygons.foreach_set("loop_start", np.arange(0, F.size, 3, dtype=np.int32))
    me.update(calc_edges=True)
    return me


def mesh_arrays(me):
    me.calc_loop_triangles()
    V = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", V)
    F = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("vertices", F)
    return V.reshape(-1, 3).astype(float), F.reshape(-1, 3)


def run_nodes(V, F, build, extra=None):
    """Uruchamia uklad wezlow na siatce i oddaje (V, F)."""
    sc = bpy.context.scene
    me = _to_mesh(V, F)
    ob = bpy.data.objects.new("ksp_tmp", me)
    sc.collection.objects.link(ob)
    trash = [ob]
    oth = None
    if extra is not None:
        oth = bpy.data.objects.new("ksp_tmp2", _to_mesh(*extra))
        sc.collection.objects.link(oth)
        trash.append(oth)

    def b(node, geo):
        if oth is None:
            return build(node, geo)
        info = node("GeometryNodeObjectInfo", Object=oth)
        return build(node, geo, info.outputs["Geometry"])
    g = _tree("ksp_tmp", b)
    md = ob.modifiers.new("n", "NODES")
    md.node_group = g
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    m2 = ev.to_mesh()
    out = mesh_arrays(m2)
    ev.to_mesh_clear()
    for o in trash:
        d = o.data
        bpy.data.objects.remove(o)
        bpy.data.meshes.remove(d)
    bpy.data.node_groups.remove(g)
    return out


def components(n, F):
    """Etykiety spojnych skladowych wierzcholkow (union przez propagacje minimum)."""
    lab = np.arange(n)
    E = np.concatenate([F[:, :2], F[:, 1:]])
    while True:
        m = np.minimum(lab[E[:, 0]], lab[E[:, 1]])
        new = lab.copy()
        np.minimum.at(new, lab[E[:, 0]], m)
        np.minimum.at(new, lab[E[:, 1]], m)
        new = new[new]
        while True:
            n2 = new[new]
            if (n2 == new).all():
                break
            new = n2
        if (new == lab).all():
            return lab
        lab = new


def volumes(V, F, lab):
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    v = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6
    return np.bincount(lab[F[:, 0]], v, minlength=len(V))


def keep(V, F, mask):
    F = F[mask]
    u, inv = np.unique(F, return_inverse=True)
    return V[u], inv.reshape(-1, 3)


def subdivide(V, F, size):
    """Dzieli duze trojkaty, zeby lokalnie ocenic co wystaje z bryly."""
    T = V[F]
    for _ in range(12):
        e = np.stack([np.linalg.norm(T[:, (i + 1) % 3] - T[:, i], axis=1) for i in range(3)], 1)
        k = e.argmax(1)
        big = e.max(1) > size
        if not big.any() or len(T) > 6000000:
            break
        S, k = T[big], k[big]
        r = np.arange(len(S))
        A, B, C = S[r, k], S[r, (k + 1) % 3], S[r, (k + 2) % 3]
        M = (A + B) / 2
        T = np.concatenate([T[~big], np.stack([A, M, C], 1), np.stack([M, B, C], 1)])
    return T.reshape(-1, 3), np.arange(len(T) * 3).reshape(-1, 3)


def make_solid(V, F, voxel, seal, min_wall, log=print):
    """V,F w mm. seal - jakie szczeliny zamykac, min_wall - najmniejsza grubosc."""
    R = max(seal / 2, voxel * 1.6)
    band = int(np.ceil(R / voxel)) + 3
    # 1. napompuj powierzchnie o R: szczeliny znikaja
    P, Q = run_nodes(V, F, lambda n, g: n(
        "GeometryNodeGridToMesh", Threshold=R,
        Grid=n("GeometryNodeMeshToSDFGrid", Mesh=g, Voxel_Size=voxel, Band_Width=band).outputs[0]).outputs[0])
    if not len(Q):
        raise RuntimeError("Model jest pusty albo za maly przy tej skali.")
    # 2. wyrzuc wewnetrzne scianki komor -> srodek staje sie pelny
    lab = components(len(P), Q)
    vol = volumes(P, Q, lab)
    ref = vol[np.abs(vol).argmax()]
    ok = vol[lab[Q[:, 0]]] * np.sign(ref) > 0
    P, Q = keep(P, Q, ok)
    if ref < 0:
        Q = Q[:, ::-1]
    # 3. cofnij napompowanie
    S, SF = run_nodes(P, Q, lambda n, g: n(
        "GeometryNodeGridToMesh", Threshold=-R,
        Grid=n("GeometryNodeMeshToSDFGrid", Mesh=g, Voxel_Size=voxel, Band_Width=band).outputs[0]).outputs[0])
    # 4. rdzen = to, co ma przynajmniej min_wall grubosci
    r = max(min_wall / 2, voxel * 0.9)
    band_c = int(np.ceil((R + r) / voxel)) + 3
    C, CF = run_nodes(P, Q, lambda n, g: n(
        "GeometryNodeGridToMesh", Threshold=-(R + r),
        Grid=n("GeometryNodeMeshToSDFGrid", Mesh=g, Voxel_Size=voxel, Band_Width=band_c).outputs[0]).outputs[0])
    from mathutils.bvhtree import BVHTree
    V2, F2 = subdivide(V, F, max(4 * voxel, min_wall * 1.5))
    cen = V2[F2].mean(1)
    cls = np.zeros(len(cen), np.int8)       # 0 dobrze, 1 za cienkie, 2 zniknelo
    solid = BVHTree.FromPolygons(S.tolist(), SF.tolist()) if len(SF) else None
    core = BVHTree.FromPolygons(C.tolist(), CF.tolist()) if len(CF) else None
    near = voxel * 1.5
    lim = r * 1.75 + voxel
    for i, c in enumerate(cen.tolist()):
        if core is not None and core.find_nearest(c, lim)[0] is not None:
            continue
        if solid is None:
            cls[i] = 2
            continue
        loc, nor, _, d = solid.find_nearest(c)
        if d > near:
            if (c[0] - loc[0]) * nor[0] + (c[1] - loc[1]) * nor[1] + (c[2] - loc[2]) * nor[2] < 0:
                continue                    # gleboko w srodku bryly
            cls[i] = 2
        else:
            cls[i] = 1
    for k, rr in ((1, r * 0.65), (2, r)):   # 5. pogrub cienkie prety, anteny, panele
        if not (cls == k).any():
            continue
        T, TF = keep(V2, F2, cls == k)
        rr = max(rr, voxel * 0.7)
        b2 = int(np.ceil(rr / voxel)) + 3
        if len(SF):
            def fuse(n, g, o):
                a = n("GeometryNodeMeshToSDFGrid", Mesh=g, Voxel_Size=voxel, Band_Width=b2).outputs[0]
                b = n("GeometryNodeMeshToSDFGrid", Mesh=o, Voxel_Size=voxel, Band_Width=b2).outputs[0]
                b = n("GeometryNodeSDFGridOffset", Grid=b, Distance=rr).outputs[0]
                u = n("GeometryNodeSDFGridBoolean", {"operation": "UNION"})
                u.id_data.links.new(a, u.inputs["Grid 2"])   # gniazdo wielokrotne
                u.id_data.links.new(b, u.inputs["Grid 2"])
                return n("GeometryNodeGridToMesh", Grid=u.outputs[0], Threshold=0.0).outputs[0]
            S, SF = run_nodes(S, SF, fuse, (T, TF))
        else:
            S, SF = run_nodes(T, TF, lambda n, g: n(
                "GeometryNodeGridToMesh", Threshold=rr,
                Grid=n("GeometryNodeMeshToSDFGrid", Mesh=g, Voxel_Size=voxel, Band_Width=b2).outputs[0]).outputs[0])
    # 6. sprzatanie: zero pecherzy, zero okruchow
    lab = components(len(S), SF)
    vol = volumes(S, SF, lab)
    if vol.sum() < 0:
        SF, vol = SF[:, ::-1], -vol
    ok = vol[lab[SF[:, 0]]] > (min_wall ** 3) * 0.5
    return keep(S, SF, ok)


def check(V, F):
    """-> (krawedzie otwarte, krawedzie wielokrotne, liczba bryl, objetosc mm3)"""
    E = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1)
    k = E[:, 0].astype(np.int64) * len(V) + E[:, 1]
    c = np.unique(k, return_counts=True)[1]
    lab = components(len(V), F)
    return int((c == 1).sum()), int((c > 2).sum()), len(np.unique(lab[F[:, 0]])), float(volumes(V, F, lab).sum())


# ---------------------------------------------------------------- ciecie i zapis
def drop_crumbs(V, F, frac=0.0005):
    """Usuwa luzne okruchy, ktore nic nie trzyma. -> (V, F, ile_zostalo_luznych)"""
    lab = components(len(V), F)
    vol = volumes(V, F, lab)
    ok = vol > vol.max() * frac
    n = int(ok.sum())
    V, F = keep(V, F, ok[lab[F[:, 0]]])
    return V, F, n - 1


def _box(lo, hi):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    V = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
    F = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                  [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])
    return V, F


def _cyl(c, axis, r, h, n=24):
    a = np.arange(n) * 2 * np.pi / n
    ring = np.stack([np.cos(a) * r, np.sin(a) * r], 1)
    V = np.concatenate([np.column_stack([ring, np.full(n, -h)]),
                        np.column_stack([ring, np.full(n, h)]), [[0, 0, -h], [0, 0, h]]])
    V = np.roll(V, axis + 1, axis=1) + np.asarray(c)      # os Z -> wybrana os
    j = np.arange(n)
    k = (j + 1) % n
    F = np.concatenate([np.stack([j, k, k + n], 1), np.stack([j, k + n, j + n], 1),
                        np.stack([k, j, np.full(n, 2 * n)], 1),
                        np.stack([j + n, k + n, np.full(n, 2 * n + 1)], 1)])
    return V, F


def boolean(A, B, op):
    sc = bpy.context.scene
    a = bpy.data.objects.new("ksp_a", _to_mesh(*A))
    b = bpy.data.objects.new("ksp_b", _to_mesh(*B))
    for o in (a, b):
        sc.collection.objects.link(o)
    m = a.modifiers.new("b", "BOOLEAN")
    m.object, m.operation, m.solver = b, op, "MANIFOLD"
    ev = a.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    out = mesh_arrays(me)
    ev.to_mesh_clear()
    for o in (a, b):
        d = o.data
        bpy.data.objects.remove(o)
        bpy.data.meshes.remove(d)
    return out


def pin_points(bvh, lo, hi, axis, pos, r, depth, want=3):
    """Miejsca na kolki: dobrze schowane w srodku przekroju."""
    from mathutils import Vector
    o = [i for i in range(3) if i != axis]
    g = [np.linspace(lo[i], hi[i], 34)[1:-1] for i in o]
    cand = []
    for x in g[0]:
        for y in g[1]:
            best = 1e9
            for d in (-depth, 0.0, depth):
                p = [0, 0, 0]
                p[o[0]], p[o[1]], p[axis] = x, y, pos + d
                loc, nor, _, dist = bvh.find_nearest(Vector(p))
                if loc is None or (Vector(p) - loc).dot(nor) > 0:
                    best = -1
                    break
                best = min(best, dist)
            if best > r + 1.0:
                p = [0, 0, 0]
                p[o[0]], p[o[1]], p[axis] = x, y, pos
                cand.append((best, p))
    out = []
    span = max(hi[i] - lo[i] for i in o)
    while cand and len(out) < want:
        if not out:
            c = max(cand)[1]
        else:
            c = max(cand, key=lambda q: min(np.linalg.norm(np.subtract(q[1], u)) for u in out))[1]
            if min(np.linalg.norm(np.subtract(c, u)) for u in out) < max(4 * r + 2, span * 0.1):
                break
        out.append(c)
    return out


def split(V, F, bed, pin_d=2.0, pin_depth=6.0):
    """Tnie bryle na kawalki mieszczace sie na stole. Otwory na kolki z filamentu 1.75."""
    from mathutils.bvhtree import BVHTree
    lo, hi = V.min(0), V.max(0)
    size = hi - lo
    cuts = []
    for ax in range(3):
        n = int(np.ceil(size[ax] / bed[ax] - 1e-6))
        cuts.append([lo[ax] + size[ax] * i / n for i in range(1, n)])
    if not any(cuts):
        return [(V, F)], 0
    bvh = BVHTree.FromPolygons(V.tolist(), F.tolist())
    pins = 0
    PV, PF, off = [], [], 0
    for ax in range(3):
        for p in cuts[ax]:
            for c in pin_points(bvh, lo, hi, ax, p, pin_d / 2, pin_depth):
                if any(np.linalg.norm(np.subtract(c, q)) < 2 * pin_depth + 2 for q in PV_centers(PV)):
                    continue
                v, f = _cyl(c, ax, pin_d / 2, pin_depth)
                PV.append(v)
                PF.append(f + off)
                off += len(v)
                pins += 1
    if pins:
        V, F = boolean((V, F), (np.concatenate(PV), np.concatenate(PF)), "DIFFERENCE")
    e = [[lo[a] - 1] + cuts[a] + [hi[a] + 1] for a in range(3)]
    out = []
    for k in range(len(e[2]) - 1):
        for j in range(len(e[1]) - 1):
            for i in range(len(e[0]) - 1):
                b = _box((e[0][i], e[1][j], e[2][k]), (e[0][i + 1], e[1][j + 1], e[2][k + 1]))
                v, f = boolean((V, F), b, "INTERSECT")
                if len(f):
                    out.append((v, f))
    return out, pins


def PV_centers(PV):
    return [v[-2:].mean(0) for v in PV]


def write_stl(path, V, F):
    T = V[F].astype(np.float32)
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    n = n / np.where(ln > 0, ln, 1)
    d = np.zeros(len(T), dtype=[("n", "<f4", 3), ("t", "<f4", (3, 3)), ("a", "<u2")])
    d["n"], d["t"] = n, T
    with open(path, "wb") as fh:
        fh.write(b"KSP Druk 3D".ljust(80, b" "))
        fh.write(np.uint32(len(T)).tobytes())
        fh.write(d.tobytes())
