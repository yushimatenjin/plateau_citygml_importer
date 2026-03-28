"""Blender operator for importing PLATEAU CityGML files.

Uses a **modal timer** so that Blender's UI stays responsive during
large imports (300+ files).  Each timer tick processes ONE GML file,
then yields back to Blender's event loop.
"""

from __future__ import annotations

import gc
import io
import os
import time

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from .constants import CATEGORY_ORDER, PLATEAU_CATEGORIES
from .file_analysis import AnalysisResult, analyze_files, filter_files
from .gml_parser import extract_polygons
from .geometry_builder import build_blender_mesh, detect_offset, Offset
from .material_builder import MaterialCache
from .zip_handler import ZipSession, list_zip_contents


# ---------------------------------------------------------------------------
# Work item — one GML file to process
# ---------------------------------------------------------------------------

class _WorkItem:
    __slots__ = ('entry_path', 'name', 'zip_path')

    def __init__(self, entry_path: str, name: str, zip_path: str | None):
        self.entry_path = entry_path
        self.name = name
        self.zip_path = zip_path  # None for direct GML files


# ---------------------------------------------------------------------------
# Operator
# ---------------------------------------------------------------------------

class IMPORT_SCENE_OT_plateau_citygml(bpy.types.Operator, ImportHelper):
    """Import PLATEAU CityGML files (.gml/.xml/.zip)"""

    bl_idname = 'import_scene.plateau_citygml'
    bl_label = 'Import PLATEAU CityGML'
    bl_options = {'REGISTER', 'UNDO', 'PRESET'}

    filter_glob: StringProperty(default='*.gml;*.xml;*.zip', options={'HIDDEN'})
    directory: StringProperty(subtype='DIR_PATH')
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement)

    lod2_mode: EnumProperty(
        name='LOD2',
        description='LOD2 handling mode',
        items=[
            ('EXCLUDE', '除外', 'Exclude LOD2 files (lighter)'),
            ('INCLUDE', '含める', 'Include LOD2 along with other LODs'),
            ('ONLY', 'のみ', 'Import only LOD2 files'),
        ],
        default='EXCLUDE',
    )

    cat_bldg: BoolProperty(name='建物 (bldg)', default=True)
    cat_dem: BoolProperty(name='地形 (dem)', default=True)
    cat_tran: BoolProperty(name='道路 (tran)', default=True)
    cat_brid: BoolProperty(name='橋梁 (brid)', default=True)
    cat_fld: BoolProperty(name='洪水浸水 (fld)', default=True)
    cat_lsld: BoolProperty(name='土砂災害 (lsld)', default=True)
    cat_luse: BoolProperty(name='土地利用 (luse)', default=True)
    cat_urf: BoolProperty(name='都市計画 (urf)', default=True)
    cat_squr: BoolProperty(name='広場 (squr)', default=True)
    cat_veg: BoolProperty(name='植生 (veg)', default=True)
    cat_wtr: BoolProperty(name='水域 (wtr)', default=True)
    cat_frn: BoolProperty(name='都市設備 (frn)', default=True)
    cat_tunl: BoolProperty(name='トンネル (tunl)', default=True)
    cat_gen: BoolProperty(name='汎用 (gen)', default=True)

    limit_bldg: IntProperty(name='建物 制限', default=0, min=0, description='0 = no limit')
    limit_dem: IntProperty(name='地形 制限', default=0, min=0)
    limit_tran: IntProperty(name='道路 制限', default=0, min=0)
    limit_brid: IntProperty(name='橋梁 制限', default=0, min=0)
    limit_fld: IntProperty(name='洪水浸水 制限', default=0, min=0)
    limit_lsld: IntProperty(name='土砂災害 制限', default=0, min=0)
    limit_luse: IntProperty(name='土地利用 制限', default=0, min=0)
    limit_urf: IntProperty(name='都市計画 制限', default=0, min=0)
    limit_squr: IntProperty(name='広場 制限', default=0, min=0)
    limit_veg: IntProperty(name='植生 制限', default=0, min=0)
    limit_wtr: IntProperty(name='水域 制限', default=0, min=0)
    limit_frn: IntProperty(name='都市設備 制限', default=0, min=0)
    limit_tunl: IntProperty(name='トンネル 制限', default=0, min=0)
    limit_gen: IntProperty(name='汎用 制限', default=0, min=0)

    skip_textures: BoolProperty(
        name='テクスチャをスキップ',
        description='Skip loading texture images (faster import)',
        default=False,
    )
    organize_by_category: BoolProperty(
        name='カテゴリ別に整理',
        description='Create a Blender collection per PLATEAU category',
        default=True,
    )

    # --- Internal (file browser) ---
    _analysis: AnalysisResult | None = None
    _detected_cats: set[str] = set()

    # --- Modal state ---
    _timer = None
    _work: list[_WorkItem] = []
    _work_idx: int = 0
    _zip_sessions: dict[str, ZipSession] = {}
    _offset: Offset | None = None
    _mat_cache: MaterialCache | None = None
    _ok: int = 0
    _fail: int = 0
    _t0: float = 0.0
    _cat_cols: dict[str, bpy.types.Collection] = {}
    _cancelled: bool = False

    # --- Helpers ---

    def _get_selected_categories(self) -> set[str]:
        return {k for k in CATEGORY_ORDER if getattr(self, f'cat_{k}', False)}

    def _get_category_limits(self) -> dict[str, int]:
        return {k: v for k in CATEGORY_ORDER if (v := getattr(self, f'limit_{k}', 0)) > 0}

    def _get_selected_lods(self) -> set[str]:
        lods = {'lod0', 'lod1'}
        if self.lod2_mode in ('INCLUDE', 'ONLY'):
            lods.add('lod2')
        return lods

    def _collect_paths(self) -> list[str]:
        return [os.path.join(self.directory, f.name) for f in self.files]

    def _rescan(self) -> None:
        paths = self._collect_paths()
        zip_paths = [p for p in paths if p.lower().endswith('.zip')]
        gml_paths = [p for p in paths if p.lower().endswith(('.gml', '.xml'))]

        all_entries: list[str] = []
        for zp in zip_paths:
            try:
                all_entries.extend(list_zip_contents(zp).gml_entries)
            except Exception:
                pass

        self._analysis = analyze_files(all_entries + gml_paths)
        self._detected_cats = {c.key for c in self._analysis.categories}

    def _get_filtered_paths(self) -> list[str]:
        if not self._analysis:
            return []
        all_paths: list[str] = []
        for cat in self._analysis.categories:
            all_paths.extend(cat.paths)
        return filter_files(
            all_paths,
            self._analysis.categories,
            self._analysis.lod_levels,
            self._get_selected_categories(),
            self._get_selected_lods(),
            self._get_category_limits(),
            self.lod2_mode == 'ONLY',
        )

    def _get_collection(self, cat_key: str | None) -> bpy.types.Collection:
        scene_col = bpy.context.scene.collection
        if not self.organize_by_category or cat_key is None:
            return scene_col
        if cat_key not in self._cat_cols:
            label = PLATEAU_CATEGORIES.get(cat_key, cat_key)
            c = bpy.data.collections.new(f'PLATEAU_{label}')
            scene_col.children.link(c)
            self._cat_cols[cat_key] = c
        return self._cat_cols[cat_key]

    # --- File browser UI ---

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def check(self, context) -> bool:
        self._rescan()
        return True

    def draw(self, context):
        layout = self.layout
        layout.prop(self, 'lod2_mode', text='LOD2')

        if self._analysis and self._analysis.categories:
            box = layout.box()
            box.label(text='カテゴリ', icon='OUTLINER_COLLECTION')
            for cat in self._analysis.categories:
                row = box.row(align=True)
                row.prop(self, f'cat_{cat.key}', text=f'{cat.label} ({len(cat.paths)})')
                row.prop(self, f'limit_{cat.key}', text='制限')

        layout.separator()
        layout.prop(self, 'skip_textures')
        layout.prop(self, 'organize_by_category')

        if self._analysis:
            layout.separator()
            layout.label(
                text=f'インポート対象: {len(self._get_filtered_paths())} ファイル',
                icon='INFO',
            )

    # --- Execute: prepare work list, start modal ---

    def execute(self, context):
        self._t0 = time.time()
        paths = self._collect_paths()
        if not paths:
            self.report({'ERROR'}, 'ファイルが選択されていません')
            return {'CANCELLED'}

        zip_paths = [p for p in paths if p.lower().endswith('.zip')]
        gml_paths = [p for p in paths if p.lower().endswith(('.gml', '.xml'))]

        self._rescan()
        filtered = set(
            self._get_filtered_paths()
            if self._analysis and self._analysis.has_structure
            else gml_paths
        )

        # Build flat work list
        work: list[_WorkItem] = []

        for zp in zip_paths:
            try:
                contents = list_zip_contents(zp)
            except Exception as e:
                self.report({'WARNING'}, f'ZIP: {e}')
                continue
            for entry in contents.gml_entries:
                if entry in filtered:
                    name = entry.replace('\\', '/').rsplit('/', 1)[-1]
                    work.append(_WorkItem(entry, name, zp))

        for gp in gml_paths:
            if gp in filtered:
                work.append(_WorkItem(gp, os.path.basename(gp), None))

        if not work:
            self.report({'WARNING'}, 'インポート対象のファイルがありません')
            return {'CANCELLED'}

        # Init modal state
        self._work = work
        self._work_idx = 0
        self._zip_sessions = {}
        self._offset = None
        self._mat_cache = MaterialCache()
        self._ok = 0
        self._fail = 0
        self._cat_cols = {}
        self._cancelled = False

        # Open ZIP sessions
        needed_zips = {w.zip_path for w in work if w.zip_path}
        for zp in needed_zips:
            try:
                zs = ZipSession(zp)
                zs.__enter__()
                self._zip_sessions[zp] = zs
            except Exception as e:
                self.report({'WARNING'}, f'ZIP open failed: {e}')

        # Start modal timer (0ms interval = as fast as possible)
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.001, window=context.window)
        wm.modal_handler_add(self)

        self.report({'INFO'}, f'PLATEAU: {len(work)} ファイルをインポート中…')
        return {'RUNNING_MODAL'}

    # --- Modal: process one file per tick ---

    def modal(self, context, event):
        if event.type == 'ESC':
            self._cancelled = True
            self._finish(context)
            self.report({'WARNING'}, 'インポートがキャンセルされました')
            return {'CANCELLED'}

        if event.type != 'TIMER':
            return {'PASS_THROUGH'}

        total = len(self._work)
        idx = self._work_idx

        if idx >= total:
            self._finish(context)
            return {'FINISHED'}

        # Process one file
        item = self._work[idx]
        self._work_idx += 1

        # Update header with progress
        pct = int((idx + 1) / total * 100)
        context.area.header_text_set(
            f'PLATEAU インポート中… {idx + 1}/{total} ({pct}%) — {item.name}'
        )

        try:
            # Get source
            if item.zip_path:
                zs = self._zip_sessions.get(item.zip_path)
                if zs is None:
                    self._fail += 1
                    return {'RUNNING_MODAL'}
                data = zs.read_gml(item.entry_path)
                if data is None:
                    self._fail += 1
                    return {'RUNNING_MODAL'}
                source = io.BytesIO(data)
            else:
                source = item.entry_path

            # Parse
            extracted = extract_polygons(source)
            if extracted.polygon_count == 0:
                return {'RUNNING_MODAL'}

            # Determine category
            from .constants import get_category_from_filename, get_category_from_path
            cat = get_category_from_path(item.entry_path) or get_category_from_filename(item.name)

            # Build mesh
            obj = build_blender_mesh(
                extracted=extracted,
                name=os.path.splitext(item.name)[0],
                offset=self._offset,
                skip_textures=self.skip_textures,
                collection=self._get_collection(cat),
                material_cache=self._mat_cache,
                zip_session=self._zip_sessions.get(item.zip_path) if item.zip_path else None,
                gml_path=item.entry_path,
            )

            if obj is not None:
                if self._offset is None and extracted.polygons:
                    self._offset = detect_offset(extracted.polygons[0].raw_coords, None)
                self._ok += 1

            # Free immediately
            extracted.polygons.clear()
            del extracted

        except Exception as e:
            self.report({'WARNING'}, f'{item.name}: {e}')
            self._fail += 1

        # Periodic GC
        if self._work_idx % 20 == 0:
            gc.collect()

        return {'RUNNING_MODAL'}

    # --- Cleanup ---

    def _finish(self, context):
        # Remove timer
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None

        # Close ZIP sessions
        for zs in self._zip_sessions.values():
            try:
                zs.__exit__(None, None, None)
            except Exception:
                pass
        self._zip_sessions.clear()

        # Clear header
        context.area.header_text_set(None)

        # Final GC
        gc.collect()

        elapsed = time.time() - self._t0
        self.report(
            {'INFO'},
            f'PLATEAU: {self._ok} imported, {self._fail} failed ({elapsed:.1f}s)',
        )

        # Clear work list
        self._work.clear()


def menu_func_import(self, context):
    self.layout.operator(
        IMPORT_SCENE_OT_plateau_citygml.bl_idname,
        text='PLATEAU CityGML (.gml/.xml/.zip)',
    )


CLASSES = (IMPORT_SCENE_OT_plateau_citygml,)
