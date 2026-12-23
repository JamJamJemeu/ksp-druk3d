# SPDX-License-Identifier: GPL-2.0-or-later
"""KSP Druk 3D - panel w widoku 3D (klawisz N, zakladka KSP)."""
import math
import os
import re
import time

import bpy
import numpy as np
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
                       FloatVectorProperty, IntProperty, PointerProperty, StringProperty)

from . import bryla, kspcraft


def find_ksp():
    """Szuka KSP w typowych miejscach Steama na wszystkich dyskach."""
    tail = os.path.join("steamapps", "common", "Kerbal Space Program")
    roots = [os.path.expanduser("~/.steam/steam"), os.path.expanduser("~/.local/share/Steam"),
             os.path.expanduser("~/Library/Application Support/Steam")]
    if os.name == "nt":
        roots = []
        for d in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            if os.path.isdir(d + ":\\"):
                roots += [d + ":\\" + x for x in ("SteamLibrary", "Steam", "Games\\Steam",
                                                "Program Files (x86)\\Steam", "Program Files\\Steam")]
    for r in roots:
        p = os.path.join(r, tail)
        if os.path.isdir(os.path.join(p, "GameData")):
            return p
    return ""


DEFAULT_KSP = find_ksp()
_db = {}


def default_out():
    d = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(d if os.path.isdir(d) else os.path.expanduser("~"), "KSP-druk3D")


def cache_dir():
    try:
        return bpy.utils.extension_path_user(__package__, path="", create=True)
    except (ValueError, OSError):
        return bpy.app.tempdir


def get_db(ksp):
    if ksp not in _db:
        _db[ksp] = kspcraft.PartDB(os.path.join(ksp, "GameData"), cache_dir())
    return _db[ksp]


def scan(ksp):
    out = []
    roots = [(os.path.join(ksp, "saves", s), s) for s in sorted(os.listdir(os.path.join(ksp, "saves")))]
    roots.append((ksp, "KSP"))
    for base, save in roots:
        for hangar in ("VAB", "SPH"):
            d = os.path.join(base, "Ships", hangar)
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if f.lower().endswith(".craft"):
                        p = os.path.join(d, f)
                        out.append((os.path.getmtime(p), f[:-6], save, p))
    return sorted(out, reverse=True)


class KSPD_Craft(bpy.types.PropertyGroup):
    save: StringProperty()
    path: StringProperty()


def on_printer(self, _ctx):
    self.bed = (220, 220, 240) if self.printer == "FDM" else (140, 80, 160)


class KSPD_Props(bpy.types.PropertyGroup):
    ksp: StringProperty(name="Folder KSP", subtype="DIR_PATH", default=DEFAULT_KSP)
    crafts: CollectionProperty(type=KSPD_Craft)
    index: IntProperty()
    solar: EnumProperty(name="Panele", items=[
        ("craft", "Jak w zapisie", "Tak jak zapisano w hangarze"),
        ("open", "Rozłożone", "Panele i anteny rozłożone"),
        ("closed", "Złożone", "Panele i anteny złożone")])
    skip_pad: BoolProperty(name="Pomiń wyrzutnię", default=True)
    printer: EnumProperty(name="Drukarka", update=on_printer, items=[
        ("FDM", "FDM (filament)", "Ścianki min. 1 mm"),
        ("RESIN", "Żywica", "Ścianki min. 0,5 mm, drobniejszy detal")])
    bed: FloatVectorProperty(name="Pole druku (mm)", size=3, default=(220, 220, 240), min=20, precision=0)
    size_mode: EnumProperty(name="Rozmiar", items=[
        ("FIT", "Zmieść na stole", "Największy rozmiar, który wejdzie w całości"),
        ("SCALE", "Skala 1:N", "Stała skala; za duży model zostanie pocięty")])
    scale: IntProperty(name="1 :", default=100, min=1, max=5000)
    detail: EnumProperty(name="Dokładność", default="NORMAL", items=[
        ("FAST", "Szybka próba", ""), ("NORMAL", "Normalna", ""), ("FINE", "Najlepsza", "Kilka razy wolniej")])
    upright: BoolProperty(name="Postaw dziobem do góry", default=False,
                          description="Dla samolotów i wahadłowców z hangaru SPH")
    out: StringProperty(name="Zapis do", subtype="DIR_PATH", default="")
    info: StringProperty()


class KSPD_UL_crafts(bpy.types.UIList):
    def draw_item(self, _c, layout, _d, item, _i, _ad, _ap, _idx):
        self.use_filter_show = True     # pole szukania zawsze widoczne
        r = layout.row()
        r.label(text=item.name, icon="MESH_CONE")
        r.label(text=item.save)


def purge(prefix):
    for c in [c for c in bpy.data.collections if c.name.startswith(prefix)]:
        for o in list(c.objects):
            me = o.data
            bpy.data.objects.remove(o)
            if me and me.users == 0:
                bpy.data.meshes.remove(me)
        bpy.data.collections.remove(c)


def child(parent, name):
    c = bpy.data.collections.new(name)
    parent.children.link(c)
    return c


def add_moves(o, part, c):
    """Animacje z gry: suwak 0..1 na obiekcie steruje ksztaltami siatki."""
    if not part["moves"]:
        return
    o.shape_key_add(name="Baza", from_mix=False)
    names = []
    for m in part["moves"]:
        nm = re.sub(r'["\\\[\]]', "", m["name"]).strip()[:50] or "ruch"
        while nm in names:
            nm += "_"
        names.append(nm)
        o[nm] = float(m["value"])
        o.id_properties_ui(nm).update(min=0.0, max=1.0, soft_min=0.0, soft_max=1.0, default=0.0,
                                      subtype="FACTOR", description="0 = początek ruchu, 1 = koniec")
        n = len(m["keys"])
        for i, k in enumerate(m["keys"], 1):
            kb = o.shape_key_add(name="%s %d%%" % (nm, 100 * i // n), from_mix=False)
            kb.data.foreach_set("co", (k - c).astype(np.float32).ravel())
            d = kb.driver_add("value").driver
            d.type = "SCRIPTED"
            v = d.variables.new()
            v.name = "t"
            v.targets[0].id = o
            v.targets[0].data_path = '["%s"]' % nm
            d.expression = "max(0, 1 - abs(t * %d - %d))" % (n, i)
    o["ksp_moves"] = "|".join(names)


def moves_of(o):
    return [x for x in o.get("ksp_moves", "").split("|") if x]


def movable(ctx):
    obs = [o for o in ctx.view_layer.objects if moves_of(o)]
    return [o for o in obs if o.select_get()] or obs


def do_import(ctx, path):
    p = ctx.scene.ksp_druk3d
    wm = ctx.window_manager
    wm.progress_begin(0, 100)
    try:
        craft = kspcraft.load_craft(path, get_db(bpy.path.abspath(p.ksp).rstrip("\\/")), p.solar, p.skip_pad,
                                    lambda i, n, _s: wm.progress_update(100 * i / max(n, 1)))
    finally:
        wm.progress_end()
    if not craft["parts"]:
        raise RuntimeError("Nie znalazłem w tym statku żadnych części z modelem.")
    for x in ("KSP statek", "KSP człon", "KSP druk"):
        purge(x)
    allv = np.concatenate([kspcraft.posed(q) for q in craft["parts"]])
    lo, hi = allv.min(0), allv.max(0)
    c = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
    root = child(ctx.scene.collection, "KSP statek: " + craft["name"])
    segs = {}
    for q in craft["parts"]:
        segs.setdefault(q["seg"], []).append(q)
    # numeracja od gory
    order = sorted(segs, key=lambda s: -max(q["verts"][:, 2].max() for q in segs[s]))
    for n, s in enumerate(order, 1):
        col = child(root, "KSP człon %02d" % n)
        for q in segs[s]:
            me = bryla._to_mesh(q["verts"] - c, q["faces"], q["title"][:60])
            o = bpy.data.objects.new(q["title"][:60], me)
            o["ksp_part"] = q["name"]
            col.objects.link(o)
            add_moves(o, q, c)
    ctx.scene["ksp_name"] = os.path.basename(path)[:-6]
    d = hi - lo
    p.info = "%d części, %.1f × %.1f × %.1f m" % (len(craft["parts"]), d[0], d[1], d[2])
    frame(ctx)
    return craft


def frame(ctx):
    for a in (ctx.screen.areas if ctx.screen else []):
        if a.type == "VIEW_3D":
            sp = a.spaces.active
            sp.clip_end = max(sp.clip_end, 2000)
            for r in a.regions:
                if r.type == "WINDOW":
                    with ctx.temp_override(area=a, region=r):
                        bpy.ops.view3d.view_all()


def visible_mesh(ctx):
    V, F, off = [], [], 0
    dg = ctx.evaluated_depsgraph_get()
    for o in ctx.view_layer.objects:
        if o.type == "MESH" and "ksp_part" in o and o.visible_get():
            ev = o.evaluated_get(dg)
            me = ev.to_mesh()
            v, f = bryla.mesh_arrays(me)
            ev.to_mesh_clear()
            t = v[f]
            f = f[np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) > 1e-12]
            if not len(f):
                continue
            M = np.array(o.matrix_world)
            V.append(v @ M[:3, :3].T + M[:3, 3])
            F.append(f + off)
            off += len(v)
    if not V:
        raise RuntimeError("Brak widocznych części. Najpierw wczytaj statek.")
    return np.concatenate(V), np.concatenate(F)


def settings(p, dims_m):
    """-> (skala, voxel, szczelina, scianka)"""
    bed = np.array(p.bed)
    if p.size_mode == "FIT":
        s = max(1, math.ceil(float((dims_m * 1000 / (bed - 3)).max()) - 1e-9))
    else:
        s = p.scale
    wall, seal, vox = (1.0, 0.6, 0.2) if p.printer == "FDM" else (0.5, 0.3, 0.1)
    cap = {"FAST": 350, "NORMAL": 750, "FINE": 1400}[p.detail]
    vox = max(vox, float(dims_m.max()) * 1000 / s / cap)
    return s, vox, max(seal, 2 * vox), max(wall, 2 * vox)


def do_print(ctx):
    p = ctx.scene.ksp_druk3d
    V, F = visible_mesh(ctx)
    if p.upright:      # dziob (+Y) do gory
        V = np.column_stack([V[:, 0], -V[:, 2], V[:, 1]])
    s, vox, seal, wall = settings(p, np.ptp(V, 0))
    V = V * 1000.0 / s
    V -= [(V[:, 0].min() + V[:, 0].max()) / 2, (V[:, 1].min() + V[:, 1].max()) / 2, V[:, 2].min()]
    S, SF = bryla.make_solid(V, F, vox, seal, wall)
    S, SF, loose = bryla.drop_crumbs(S, SF)
    pieces, pins = bryla.split(S, SF, np.array(p.bed))
    name = re.sub(r'[<>:"/\\|?*]', "_", ctx.scene.get("ksp_name", "statek")).strip(" .") or "statek"
    base = bpy.path.abspath(p.out) if p.out else default_out()
    folder = os.path.join(base, name)
    os.makedirs(folder, exist_ok=True)
    purge("KSP druk")
    col = child(ctx.scene.collection, "KSP druk 1_%d" % s)
    bad, files, x = 0, [], 0.0
    k = s / 1000.0
    width = float(np.ptp(V[:, 0])) * k
    for i, (v, f) in enumerate(pieces, 1):
        op, mult, _n, _vol = bryla.check(v, f)
        bad += op + mult
        fn = "%s 1_%d%s.stl" % (name, s, " cz%02d" % i if len(pieces) > 1 else "")
        z = v - [(v[:, 0].min() + v[:, 0].max()) / 2, (v[:, 1].min() + v[:, 1].max()) / 2, v[:, 2].min()]
        bryla.write_stl(os.path.join(folder, fn), z, f)
        files.append(fn)
        o = bpy.data.objects.new(fn[:-4], bryla._to_mesh(z, f, fn[:-4]))
        o.scale = (k, k, k)
        w = float(np.ptp(v[:, 0])) * k
        if i == 1:
            x = width * 0.6
        o.location = (x + w / 2, 0, 0)
        x += w * 1.15
        col.objects.link(o)
    frame(ctx)
    d = np.ptp(S, 0)
    msg = "1:%d, %.0f × %.0f × %.0f mm, plików: %d" % (s, d[0], d[1], d[2], len(files))
    if pins:
        msg += ", otwory na kołki 2 mm"
    return {"msg": msg, "folder": folder, "files": files, "bad": bad, "loose": loose, "scale": s,
            "dims": [float(q) for q in d], "voxel": vox}


class KSPD_OT_refresh(bpy.types.Operator):
    bl_idname = "ksp_druk3d.refresh"
    bl_label = "Odśwież listę statków"

    def execute(self, ctx):
        p = ctx.scene.ksp_druk3d
        try:
            cr = scan(bpy.path.abspath(p.ksp).rstrip("\\/"))
        except OSError:
            self.report({"ERROR"}, "Nie widzę folderu KSP - sprawdź ścieżkę")
            return {"CANCELLED"}
        p.crafts.clear()
        for _t, n, s, f in cr:
            i = p.crafts.add()
            i.name, i.save, i.path = n, s, f
        p.index = 0
        return {"FINISHED"}


class KSPD_OT_import(bpy.types.Operator):
    bl_idname = "ksp_druk3d.load"
    bl_label = "1. Wczytaj statek"
    bl_description = "Czyta statek prosto z zapisu KSP, gra nie musi być włączona"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        p = ctx.scene.ksp_druk3d
        if not 0 <= p.index < len(p.crafts):
            self.report({"ERROR"}, "Najpierw wybierz statek z listy")
            return {"CANCELLED"}
        it = p.crafts[p.index]
        p.upright = False
        try:
            c = do_import(ctx, it.path)
        except (OSError, RuntimeError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        for n in c["notes"]:
            self.report({"WARNING"}, n)
        self.report({"INFO"}, "Wczytano: " + p.info)
        return {"FINISHED"}


class KSPD_OT_print(bpy.types.Operator):
    bl_idname = "ksp_druk3d.prepare"
    bl_label = "2. PRZYGOTUJ DO DRUKU"
    bl_description = "Robi szczelną bryłę z widocznych części, tnie jeśli trzeba i zapisuje STL"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        p = ctx.scene.ksp_druk3d
        t = time.time()
        ctx.window.cursor_set("WAIT") if ctx.window else None
        try:
            r = do_print(ctx)
        except (OSError, RuntimeError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        finally:
            ctx.window.cursor_set("DEFAULT") if ctx.window else None
        p.info = r["msg"]
        ctx.scene["ksp_folder"] = r["folder"]
        if r["bad"]:
            self.report({"WARNING"}, "Siatka ma %d błędnych krawędzi - użyj naprawy w slicerze" % r["bad"])
        if r["loose"] > 0:
            self.report({"WARNING"}, "%d elementów nie dotyka reszty - sprawdź je w slicerze" % r["loose"])
        self.report({"INFO"}, "Gotowe w %d s: %s" % (time.time() - t, r["msg"]))
        return {"FINISHED"}


class KSPD_OT_only(bpy.types.Operator):
    bl_idname = "ksp_druk3d.only_selected"
    bl_label = "Tylko zaznaczone"
    bl_description = "Ukrywa wszystkie części poza zaznaczonymi - drukowane jest to, co widać"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        parts = [o for o in ctx.view_layer.objects if "ksp_part" in o]
        if not any(o.select_get() for o in parts):
            self.report({"ERROR"}, "Zaznacz części, które chcesz zostawić")
            return {"CANCELLED"}
        for o in parts:
            if not o.select_get():
                o.hide_set(True)
        return {"FINISHED"}


class KSPD_OT_all(bpy.types.Operator):
    bl_idname = "ksp_druk3d.show_all"
    bl_label = "Pokaż wszystko"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        for o in ctx.view_layer.objects:
            if "ksp_part" in o:
                o.hide_set(False)
        return {"FINISHED"}


class KSPD_OT_anim(bpy.types.Operator):
    bl_idname = "ksp_druk3d.anim"
    bl_label = "Zamknij / otwórz"
    bl_description = "Wszystkie ruchy zaznaczonych części (bez zaznaczenia: całego statku)"
    bl_options = {"REGISTER", "UNDO"}
    pos: FloatProperty(name="Otwarcie", default=0.0, min=0.0, max=1.0, subtype="FACTOR")

    def execute(self, ctx):
        obs = movable(ctx)
        if not obs:
            self.report({"WARNING"}, "W tym statku nie ma ruchomych części")
            return {"CANCELLED"}
        for o in obs:
            if o.animation_data and o.animation_data.action:
                o.animation_data.action = None      # klatki kluczowe nie moga nadpisywac
            for n in moves_of(o):
                o[n] = self.pos
            o.update_tag()
        return {"FINISHED"}


class KSPD_OT_timeline(bpy.types.Operator):
    bl_idname = "ksp_druk3d.timeline"
    bl_label = "Nagraj ruch na oś czasu"
    bl_description = "Klatki 1-100: od zamkniętego do otwartego. Potem spacja odtwarza"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        obs = movable(ctx)
        if not obs:
            self.report({"WARNING"}, "W tym statku nie ma ruchomych części")
            return {"CANCELLED"}
        for o in obs:
            for n in moves_of(o):
                for fr, v in ((1, 0.0), (100, 1.0)):
                    o[n] = v
                    o.keyframe_insert(data_path='["%s"]' % n, frame=fr)
        ctx.scene.frame_start, ctx.scene.frame_end = 1, 100
        ctx.scene.frame_set(1)
        return {"FINISHED"}


class KSPD_OT_folder(bpy.types.Operator):
    bl_idname = "ksp_druk3d.folder"
    bl_label = "Otwórz folder z STL"

    def execute(self, ctx):
        bpy.ops.wm.path_open(filepath=ctx.scene.get("ksp_folder", default_out()))
        return {"FINISHED"}


class KSPD_PT_panel(bpy.types.Panel):
    bl_label = "KSP Druk 3D"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "KSP"

    def draw(self, ctx):
        p = ctx.scene.ksp_druk3d
        l = self.layout
        l.operator("ksp_druk3d.refresh", icon="FILE_REFRESH")
        l.template_list("KSPD_UL_crafts", "", p, "crafts", p, "index", rows=8)
        r = l.row()
        r.prop(p, "solar", text="Panele")
        l.prop(p, "skip_pad")
        r = l.row()
        r.scale_y = 1.5
        r.operator("ksp_druk3d.load", icon="IMPORT")
        r = l.row(align=True)
        r.operator("ksp_druk3d.only_selected")
        r.operator("ksp_druk3d.show_all")
        b = l.box()
        b.label(text="Ruchome części", icon="ANIM")
        o = ctx.object
        if o and moves_of(o):
            b.label(text=o.name)
            for n in moves_of(o):
                b.prop(o, '["%s"]' % n, text=n, slider=True)
        else:
            b.label(text="Kliknij część, żeby zobaczyć suwaki")
        r = b.row(align=True)
        r.operator("ksp_druk3d.anim", text="Zamknij", icon="LOCKED").pos = 0.0
        r.operator("ksp_druk3d.anim", text="Otwórz", icon="UNLOCKED").pos = 1.0
        b.operator("ksp_druk3d.timeline", icon="PLAY")
        b = l.box()
        b.prop(p, "printer")
        b.prop(p, "bed")
        b.prop(p, "size_mode")
        if p.size_mode == "SCALE":
            b.prop(p, "scale")
        b.prop(p, "detail")
        b.prop(p, "upright")
        r = l.row()
        r.scale_y = 2.0
        r.operator("ksp_druk3d.prepare", icon="MOD_REMESH")
        if p.info:
            l.label(text=p.info, icon="INFO")
        if "ksp_folder" in ctx.scene:
            l.operator("ksp_druk3d.folder", icon="FILE_FOLDER")


class KSPD_PT_paths(bpy.types.Panel):
    bl_label = "Foldery"
    bl_parent_id = "KSPD_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "KSP"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, ctx):
        p = ctx.scene.ksp_druk3d
        self.layout.prop(p, "ksp")
        self.layout.prop(p, "out")
        self.layout.label(text="Puste = Dokumenty/KSP-druk3D")


CLASSES = (KSPD_Craft, KSPD_Props, KSPD_UL_crafts, KSPD_OT_refresh, KSPD_OT_import, KSPD_OT_print,
           KSPD_OT_only, KSPD_OT_all, KSPD_OT_anim, KSPD_OT_timeline, KSPD_OT_folder, KSPD_PT_panel, KSPD_PT_paths)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.ksp_druk3d = PointerProperty(type=KSPD_Props)


def unregister():
    del bpy.types.Scene.ksp_druk3d
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
