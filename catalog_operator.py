"""PLATEAU Catalog browser — search cities, download CityGML from the cloud.

Provides two operators:
1. ``IMPORT_SCENE_OT_plateau_catalog`` — dialog for city search + resource select
2. Downloads to temp ZIP → feeds into the file-based import operator
"""

from __future__ import annotations

import gc
import io
import os
import tempfile
import threading
import time

import bpy
from bpy.props import EnumProperty, StringProperty

from .plateau_api import (
    PlateauCity,
    CityGmlResource,
    fetch_plateau_cities,
    fetch_citygml_resources,
    download_zip,
)
from .constants import CATEGORY_ORDER, PLATEAU_CATEGORIES
from .gml_parser import extract_polygons
from .geometry_builder import build_blender_mesh, detect_offset, Offset
from .material_builder import MaterialCache
from .zip_handler import ZipSession, list_zip_contents

# ---------------------------------------------------------------------------
# Module-level state (shared between enum callbacks and operators)
# ---------------------------------------------------------------------------

_cities: list[PlateauCity] = []
_filtered_cities: list[PlateauCity] = []
_resources: list[CityGmlResource] = []
_last_search: str = ''
_last_city_code: str = ''


def _format_city(c: PlateauCity) -> str:
    types = ','.join(c.types[:4])
    lods = '/'.join(f'LOD{l}' for l in c.lods)
    return f'{c.pref} {c.name}  [{types}] {lods}'


def _refresh_filtered(search: str) -> None:
    global _filtered_cities, _last_search
    if search == _last_search and _filtered_cities:
        return
    _last_search = search
    q = search.lower().strip()
    if not q:
        _filtered_cities = _cities[:200]  # cap for enum performance
    else:
        _filtered_cities = [
            c for c in _cities
            if q in c.name.lower() or q in c.pref.lower() or q in c.code
        ][:200]


# ---------------------------------------------------------------------------
# Dynamic enum callbacks
# ---------------------------------------------------------------------------

def _city_enum_items(self, context):
    search = self.get('search', '')
    _refresh_filtered(search)
    if not _filtered_cities:
        return [('NONE', '（検索結果なし）', '', 0)]
    return [
        (c.code, _format_city(c), f'{c.pref}{c.name} ({c.code})', i)
        for i, c in enumerate(_filtered_cities)
    ]


def _resource_enum_items(self, context):
    if not _resources:
        return [('NONE', '（都市を選択してください）', '', 0)]
    return [
        (str(i), r.name, r.url, i)
        for i, r in enumerate(_resources)
    ]


# ---------------------------------------------------------------------------
# Step 1: Catalog browser dialog
# ---------------------------------------------------------------------------

class IMPORT_SCENE_OT_plateau_catalog(bpy.types.Operator):
    """Browse the PLATEAU catalog and download CityGML data"""

    bl_idname = 'import_scene.plateau_catalog'
    bl_label = 'PLATEAU カタログ'
    bl_options = {'REGISTER', 'INTERNAL'}

    search: StringProperty(
        name='検索',
        description='都市名・都道府県名・市区町村コードで検索',
        default='',
    )
    city: EnumProperty(
        name='都市',
        items=_city_enum_items,
    )
    resource: EnumProperty(
        name='データ',
        items=_resource_enum_items,
    )

    _fetching: bool = False
    _fetch_error: str = ''
    _resources_fetched: bool = False

    def invoke(self, context, event):
        global _cities, _filtered_cities, _resources, _last_search, _last_city_code

        # Fetch city list (blocking — typically ~1-2s)
        self._fetching = True
        self._fetch_error = ''
        self._resources_fetched = False
        _resources = []
        _last_search = ''
        _last_city_code = ''

        try:
            _cities = fetch_plateau_cities()
            _refresh_filtered('')
        except Exception as e:
            self._fetch_error = str(e)
            _cities = []
            _filtered_cities = []

        self._fetching = False
        return context.window_manager.invoke_props_dialog(self, width=500)

    def check(self, context) -> bool:
        global _resources, _last_city_code

        # Update search filter
        _refresh_filtered(self.search)

        # When city selection changes, fetch resources
        city_code = self.city
        if city_code and city_code != 'NONE' and city_code != _last_city_code:
            _last_city_code = city_code
            _resources = []
            self._resources_fetched = False

            # Find city
            city = next((c for c in _cities if c.code == city_code), None)
            if city:
                try:
                    resources, _ = fetch_citygml_resources(city.name, city.code)
                    _resources = resources
                    self._resources_fetched = True
                except Exception as e:
                    self._fetch_error = f'リソース取得失敗: {e}'

        return True

    def draw(self, context):
        layout = self.layout

        if self._fetch_error:
            layout.label(text=self._fetch_error, icon='ERROR')

        layout.label(text=f'{len(_cities)} 都市が利用可能', icon='WORLD_DATA')
        layout.prop(self, 'search', icon='VIEWZOOM')
        layout.prop(self, 'city')

        if _resources:
            layout.separator()
            layout.label(text=f'{len(_resources)} 件のCityGMLデータ', icon='PACKAGE')
            layout.prop(self, 'resource')
        elif self._resources_fetched:
            layout.label(text='CityGMLリソースが見つかりません', icon='INFO')

    def execute(self, context):
        # Validate selection
        res_idx = self.resource
        if res_idx == 'NONE' or not _resources:
            self.report({'ERROR'}, 'データを選択してください')
            return {'CANCELLED'}

        try:
            idx = int(res_idx)
        except ValueError:
            self.report({'ERROR'}, '無効な選択です')
            return {'CANCELLED'}

        if idx < 0 or idx >= len(_resources):
            self.report({'ERROR'}, '無効なリソースインデックス')
            return {'CANCELLED'}

        resource = _resources[idx]

        # Store URL in scene for the download operator to pick up
        context.scene['_plateau_download_url'] = resource.url
        context.scene['_plateau_download_name'] = resource.name

        # Launch the download+import operator
        bpy.ops.import_scene.plateau_download('INVOKE_DEFAULT')

        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Step 2: Download + Import (modal for progress)
# ---------------------------------------------------------------------------

class IMPORT_SCENE_OT_plateau_download(bpy.types.Operator):
    """Download and import a PLATEAU CityGML ZIP from the cloud"""

    bl_idname = 'import_scene.plateau_download'
    bl_label = 'PLATEAU ダウンロード'
    bl_options = {'REGISTER', 'INTERNAL'}

    # --- Modal state ---
    _timer = None
    _thread: threading.Thread | None = None
    _zip_path: str | None = None
    _download_error: str | None = None
    _download_done: bool = False
    _downloaded: int = 0
    _total: int = 0

    # Import state (reused from main operator logic)
    _import_items: list[tuple[str, str]] = []  # (entry_path, name)
    _import_idx: int = 0
    _zip_session: ZipSession | None = None
    _offset: Offset | None = None
    _mat_cache: MaterialCache | None = None
    _ok: int = 0
    _fail: int = 0
    _phase: str = 'download'  # 'download' | 'import'
    _t0: float = 0.0

    def invoke(self, context, event):
        url = context.scene.get('_plateau_download_url', '')
        name = context.scene.get('_plateau_download_name', '')

        if not url:
            self.report({'ERROR'}, 'ダウンロードURLが設定されていません')
            return {'CANCELLED'}

        self._t0 = time.time()
        self._phase = 'download'
        self._download_done = False
        self._download_error = None
        self._zip_path = None
        self._downloaded = 0
        self._total = 0

        # Start download in background thread
        def _do_download():
            try:
                def on_progress(downloaded, total):
                    self._downloaded = downloaded
                    self._total = total

                self._zip_path = download_zip(url, on_progress)
                self._download_done = True
            except Exception as e:
                self._download_error = str(e)
                self._download_done = True

        self._thread = threading.Thread(target=_do_download, daemon=True)
        self._thread.start()

        # Start modal timer
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.1, window=context.window)
        wm.modal_handler_add(self)

        context.area.header_text_set(f'PLATEAU ダウンロード中… {name}')
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'ESC':
            self._cleanup(context)
            self.report({'WARNING'}, 'キャンセルされました')
            return {'CANCELLED'}

        if event.type != 'TIMER':
            return {'PASS_THROUGH'}

        if self._phase == 'download':
            return self._modal_download(context)
        else:
            return self._modal_import(context)

    def _modal_download(self, context):
        # Update progress display
        if self._total > 0:
            mb = self._downloaded / (1024 * 1024)
            total_mb = self._total / (1024 * 1024)
            pct = int(self._downloaded / self._total * 100)
            context.area.header_text_set(
                f'PLATEAU ダウンロード中… {mb:.1f}/{total_mb:.1f} MB ({pct}%)'
            )
        elif self._downloaded > 0:
            mb = self._downloaded / (1024 * 1024)
            context.area.header_text_set(f'PLATEAU ダウンロード中… {mb:.1f} MB')

        if not self._download_done:
            return {'RUNNING_MODAL'}

        # Download complete
        if self._download_error:
            self._cleanup(context)
            self.report({'ERROR'}, f'ダウンロード失敗: {self._download_error}')
            return {'CANCELLED'}

        if not self._zip_path:
            self._cleanup(context)
            self.report({'ERROR'}, 'ダウンロードファイルが見つかりません')
            return {'CANCELLED'}

        # Transition to import phase
        try:
            contents = list_zip_contents(self._zip_path)
        except Exception as e:
            self._cleanup(context)
            self.report({'ERROR'}, f'ZIP解析失敗: {e}')
            return {'CANCELLED'}

        if not contents.gml_entries:
            self._cleanup(context)
            self.report({'WARNING'}, 'ZIP内にGMLファイルがありません')
            return {'CANCELLED'}

        self._import_items = [
            (entry, entry.replace('\\', '/').rsplit('/', 1)[-1])
            for entry in contents.gml_entries
        ]
        self._import_idx = 0
        self._ok = 0
        self._fail = 0
        self._mat_cache = MaterialCache()
        self._offset = None

        try:
            self._zip_session = ZipSession(self._zip_path)
            self._zip_session.__enter__()
        except Exception as e:
            self._cleanup(context)
            self.report({'ERROR'}, f'ZIP open失敗: {e}')
            return {'CANCELLED'}

        self._phase = 'import'
        context.area.header_text_set(
            f'PLATEAU インポート準備中… {len(self._import_items)} ファイル'
        )
        return {'RUNNING_MODAL'}

    def _modal_import(self, context):
        total = len(self._import_items)
        idx = self._import_idx

        if idx >= total:
            self._cleanup(context)
            elapsed = time.time() - self._t0
            self.report(
                {'INFO'},
                f'PLATEAU: {self._ok} imported, {self._fail} failed ({elapsed:.1f}s)',
            )
            return {'FINISHED'}

        entry_path, name = self._import_items[idx]
        self._import_idx += 1

        pct = int((idx + 1) / total * 100)
        context.area.header_text_set(
            f'PLATEAU インポート中… {idx + 1}/{total} ({pct}%) — {name}'
        )

        try:
            if self._zip_session is None:
                self._fail += 1
                return {'RUNNING_MODAL'}

            data = self._zip_session.read_gml(entry_path)
            if data is None:
                self._fail += 1
                return {'RUNNING_MODAL'}

            extracted = extract_polygons(io.BytesIO(data))
            del data

            if extracted.polygon_count == 0:
                return {'RUNNING_MODAL'}

            from .constants import get_category_from_filename, get_category_from_path
            cat = get_category_from_path(entry_path) or get_category_from_filename(name)

            # Get or create collection
            scene_col = context.scene.collection
            col = scene_col
            if cat:
                label = PLATEAU_CATEGORIES.get(cat, cat)
                col_name = f'PLATEAU_{label}'
                existing = bpy.data.collections.get(col_name)
                if existing:
                    col = existing
                else:
                    col = bpy.data.collections.new(col_name)
                    scene_col.children.link(col)

            obj = build_blender_mesh(
                extracted=extracted,
                name=os.path.splitext(name)[0],
                offset=self._offset,
                skip_textures=False,
                collection=col,
                material_cache=self._mat_cache,
                zip_session=self._zip_session,
                gml_path=entry_path,
            )

            if obj is not None:
                if self._offset is None and extracted.polygons:
                    self._offset = detect_offset(extracted.polygons[0].raw_coords, None)
                self._ok += 1

            extracted.polygons.clear()
            del extracted

        except Exception as e:
            self.report({'WARNING'}, f'{name}: {e}')
            self._fail += 1

        if self._import_idx % 20 == 0:
            gc.collect()

        return {'RUNNING_MODAL'}

    def _cleanup(self, context):
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None

        if self._zip_session is not None:
            try:
                self._zip_session.__exit__(None, None, None)
            except Exception:
                pass
            self._zip_session = None

        # Clean up temp ZIP
        if self._zip_path and os.path.exists(self._zip_path):
            try:
                os.unlink(self._zip_path)
            except OSError:
                pass
            self._zip_path = None

        if self._thread is not None:
            self._thread.join(timeout=1)
            self._thread = None

        context.area.header_text_set(None)
        gc.collect()


# ---------------------------------------------------------------------------
# Menu entry
# ---------------------------------------------------------------------------

def menu_func_catalog(self, context):
    self.layout.operator(
        IMPORT_SCENE_OT_plateau_catalog.bl_idname,
        text='PLATEAU カタログからダウンロード',
        icon='URL',
    )


CATALOG_CLASSES = (
    IMPORT_SCENE_OT_plateau_catalog,
    IMPORT_SCENE_OT_plateau_download,
)
