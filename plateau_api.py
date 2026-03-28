"""PLATEAU API client — fetch city list and CityGML download URLs.

Uses only Python stdlib (urllib).  No external dependencies.

Data flow:
1. PLATEAU datasets API → city list with available data types
2. G-Spatial CKAN API  → CityGML ZIP download URLs for a city
"""

from __future__ import annotations

import json
import os
import tempfile
import urllib.request
import urllib.error
import urllib.parse
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------

@dataclass
class PlateauCity:
    code: str           # 5-digit city_code
    name: str           # Japanese city name
    pref: str           # Prefecture name
    pref_code: str      # 2-digit prefecture code
    ward: str = ''
    ward_code: str = ''
    year: int = 0
    types: list[str] = field(default_factory=list)   # bldg, dem, tran, ...
    lods: list[str] = field(default_factory=list)     # "1", "2", ...
    has_texture: bool = False


@dataclass
class CityGmlResource:
    name: str           # e.g. "CityGML（v5）"
    url: str            # ZIP download URL
    format: str = 'ZIP'


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------

PLATEAU_API = 'https://api.plateauview.mlit.go.jp/datacatalog/plateau-datasets'
CKAN_SEARCH = 'https://www.geospatial.jp/ckan/api/3/action/package_search'

# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

_cities_cache: list[PlateauCity] | None = None


def clear_cache() -> None:
    global _cities_cache
    _cities_cache = None


# ---------------------------------------------------------------------------
# Fetch cities
# ---------------------------------------------------------------------------

def fetch_plateau_cities() -> list[PlateauCity]:
    """Fetch the full city list from the PLATEAU datasets API.

    Results are cached in-memory after the first call.
    """
    global _cities_cache
    if _cities_cache is not None:
        return _cities_cache

    req = urllib.request.Request(PLATEAU_API, headers={'User-Agent': 'PLATEAU-Blender-Addon/1.0'})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode('utf-8'))

    datasets = data.get('datasets', [])

    # Aggregate by city_code
    city_map: dict[str, dict] = {}
    for d in datasets:
        code = d.get('city_code', '')
        city_name = d.get('city', '')
        if not code or not city_name:
            continue

        if code in city_map:
            existing = city_map[code]
            existing['types'].add(d.get('type_en', ''))
            existing['lods'].add(str(d.get('lod', '')))
            yr = d.get('year', 0)
            if yr > existing['year']:
                existing['year'] = yr
            if d.get('texture'):
                existing['has_texture'] = True
        else:
            city_map[code] = {
                'code': code,
                'name': city_name,
                'pref': d.get('pref', ''),
                'pref_code': d.get('pref_code') or code[:2],
                'ward': d.get('ward') or '',
                'ward_code': d.get('ward_code') or '',
                'year': d.get('year', 0),
                'types': {d.get('type_en', '')},
                'lods': {str(d.get('lod', ''))},
                'has_texture': bool(d.get('texture')),
            }

    cities = [
        PlateauCity(
            code=v['code'],
            name=v['name'],
            pref=v['pref'],
            pref_code=v['pref_code'],
            ward=v['ward'],
            ward_code=v['ward_code'],
            year=v['year'],
            types=sorted(v['types'] - {''}),
            lods=sorted(v['lods'] - {''}),
            has_texture=v['has_texture'],
        )
        for v in city_map.values()
    ]
    cities.sort(key=lambda c: (c.pref_code, c.code))

    _cities_cache = cities
    return cities


# ---------------------------------------------------------------------------
# Fetch CityGML resources for a city
# ---------------------------------------------------------------------------

def fetch_citygml_resources(
    city_name: str,
    city_code: str,
) -> tuple[list[CityGmlResource], str | None]:
    """Search CKAN for CityGML ZIP resources for a given city.

    Returns (resources, ckan_page_url).
    """
    q = f'plateau {city_name}'
    params = urllib.parse.urlencode({'q': q, 'rows': '10'})
    url = f'{CKAN_SEARCH}?{params}'

    req = urllib.request.Request(url, headers={'User-Agent': 'PLATEAU-Blender-Addon/1.0'})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode('utf-8'))

    results = data.get('result', {}).get('results', [])

    # Find dataset matching the city code
    dataset = None
    for d in results:
        if city_code in d.get('name', ''):
            dataset = d
            break
    if dataset is None:
        return [], None

    ckan_url = f'https://www.geospatial.jp/ckan/dataset/{dataset["name"]}'

    resources = []
    for r in dataset.get('resources', []):
        name_lower = r.get('name', '').lower()
        if ('citygml' in name_lower or 'city gml' in name_lower) and r.get('format') == 'ZIP':
            resources.append(CityGmlResource(
                name=r['name'],
                url=r['url'],
                format=r['format'],
            ))

    return resources, ckan_url


# ---------------------------------------------------------------------------
# Download ZIP
# ---------------------------------------------------------------------------

def download_zip(
    url: str,
    on_progress=None,
) -> str:
    """Download a ZIP file to a temporary path.

    Parameters
    ----------
    url : str
        Download URL.
    on_progress : callable, optional
        ``on_progress(downloaded_bytes, total_bytes)``

    Returns
    -------
    str
        Path to the downloaded temp file.
    """
    req = urllib.request.Request(url, headers={'User-Agent': 'PLATEAU-Blender-Addon/1.0'})
    resp = urllib.request.urlopen(req, timeout=120)

    total = int(resp.headers.get('Content-Length', 0))
    downloaded = 0

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.zip')
    try:
        while True:
            chunk = resp.read(1024 * 256)  # 256KB chunks
            if not chunk:
                break
            tmp.write(chunk)
            downloaded += len(chunk)
            if on_progress:
                on_progress(downloaded, total)
        tmp.close()
    except Exception:
        tmp.close()
        os.unlink(tmp.name)
        raise

    return tmp.name
