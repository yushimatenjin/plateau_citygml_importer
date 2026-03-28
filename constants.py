"""PLATEAU category definitions and path-based detection utilities."""

import re

PLATEAU_CATEGORIES = {
    'bldg': '建物',
    'dem': '地形',
    'tran': '道路',
    'brid': '橋梁',
    'fld': '洪水浸水',
    'lsld': '土砂災害',
    'luse': '土地利用',
    'urf': '都市計画',
    'squr': '広場',
    'veg': '植生',
    'wtr': '水域',
    'frn': '都市設備',
    'tunl': 'トンネル',
    'gen': '汎用',
}

CATEGORY_ORDER = list(PLATEAU_CATEGORIES.keys())

_RE_FILE_LOD = re.compile(r'[_]lod(\d)', re.IGNORECASE)
_RE_DIR_LOD = re.compile(r'[/\\]lod(\d)(?=[/\\])', re.IGNORECASE)
_RE_CITYGML_LOD = re.compile(r'citygml_(\d)', re.IGNORECASE)
_RE_UDX_CATEGORY = re.compile(r'[\\/]udx[\\/]([^\\/]+)[\\/]', re.IGNORECASE)


def get_lod_from_path(path: str) -> str | None:
    """Detect LOD from path: _lod2 -> lod2, /lod1/ -> lod1, citygml_2 -> lod2."""
    parts = re.split(r'[/\\]', path)
    filename = parts[-1] if parts else path

    m = _RE_FILE_LOD.search(filename)
    if m:
        return 'lod' + m.group(1)

    m = _RE_DIR_LOD.search(path)
    if m:
        return 'lod' + m.group(1)

    m = _RE_CITYGML_LOD.search(filename)
    if m:
        return 'lod' + m.group(1)

    return None


def get_category_from_path(path: str) -> str | None:
    """Extract PLATEAU category from path: /udx/bldg/ -> 'bldg'."""
    m = _RE_UDX_CATEGORY.search(path)
    return m.group(1).lower() if m else None


def get_category_from_filename(name: str) -> str | None:
    """Detect PLATEAU category from filename: 53392546_bldg_lod2.gml -> 'bldg'."""
    lower = name.lower()
    for key in CATEGORY_ORDER:
        if f'_{key}_' in lower or f'_{key}.' in lower:
            return key
    return None
