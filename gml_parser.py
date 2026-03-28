"""CityGML XML parser — event-driven iterparse, O(n) memory-efficient.

Streams through the XML using start/end events (like SAX) so only the
current element's context lives in memory.  Processed top-level children
are cleared from the tree immediately.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------

@dataclass
class PolygonInput:
    raw_coords: list[float]
    face_id: str = ''
    ring_id: str = ''


@dataclass
class TextureEntry:
    image_uri: str
    uv_coords: list[float]


@dataclass
class ColorEntry:
    r: float
    g: float
    b: float


@dataclass
class ExtractedData:
    polygons: list[PolygonInput] = field(default_factory=list)
    polygon_count: int = 0
    texture_map: dict[str, TextureEntry] = field(default_factory=dict)
    color_map: dict[str, ColorEntry] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# LOD priority
# ---------------------------------------------------------------------------

_LOD_PRIORITIES: dict[str, int] = {
    'lod2MultiSurface': 0,
    'lod2Solid': 1,
    'lod1Solid': 2,
    'lod1MultiSurface': 3,
    'lod0RoofEdge': 4,
    'lod0FootPrint': 5,
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _local(tag: str) -> str:
    """'{uri}name' -> 'name'"""
    i = tag.find('}')
    return tag[i + 1:] if i >= 0 else tag


def _prefix(tag: str) -> str:
    """'{uri}name' -> uri part for prefix matching, or '' if no namespace."""
    if tag.startswith('{'):
        return tag[1:tag.index('}')]
    return ''


def _is_bldg_ns(uri: str) -> bool:
    return 'building' in uri or uri == 'bldg'


def _get_gml_id(attrib: dict[str, str]) -> str:
    for k, v in attrib.items():
        ln = _local(k)
        if ln == 'id':
            ns = _prefix(k)
            if not ns or 'gml' in ns:
                return v
    return ''


def _parse_floats(text: str) -> list[float]:
    out: list[float] = []
    for t in text.split():
        try:
            out.append(float(t))
        except ValueError:
            pass
    return out


# ---------------------------------------------------------------------------
# Building context
# ---------------------------------------------------------------------------

class _BuildingCtx:
    __slots__ = ('by_lod', 'all_polys', 'lod_priority')

    def __init__(self) -> None:
        self.by_lod: dict[int, list[PolygonInput]] = {}
        self.all_polys: list[PolygonInput] = []
        self.lod_priority: int = -1

    def flush(self) -> list[PolygonInput]:
        """Return best-LOD polygons, or all if no LOD found."""
        best = min(self.by_lod.keys(), default=-1)
        if best >= 0 and self.by_lod[best]:
            return self.by_lod[best]
        return self.all_polys


# ---------------------------------------------------------------------------
# Main event-driven parser
# ---------------------------------------------------------------------------

def extract_polygons(source, on_progress=None) -> ExtractedData:
    """Parse CityGML and extract polygons + appearance.

    Parameters
    ----------
    source : str, bytes, or file-like
        File path, bytes, or file-like object.
    on_progress : callable, optional
        ``on_progress(polygon_count)`` called periodically.
    """
    result = ExtractedData()

    # -- State --
    bldg_stack: list[_BuildingCtx] = []
    bldg: _BuildingCtx | None = None
    has_buildings = False

    in_exterior = False
    current_face_id = ''
    current_ring_id = ''

    in_pos_list = False
    pos_list_buf: list[str] = []

    # Appearance — ParameterizedTexture
    in_param_tex = False
    param_tex_uri = ''
    in_image_uri = False
    image_uri_buf: list[str] = []
    in_tex_coords = False
    tex_coord_ring = ''
    tex_coord_buf: list[str] = []

    # Appearance — X3DMaterial
    in_x3d_mat = False
    in_diffuse = False
    diffuse_buf: list[str] = []
    mat_targets: list[str] = []
    in_mat_target = False
    mat_target_buf: list[str] = []

    # Element stack for tree clearing
    root = None
    depth = 0

    try:
        context = ET.iterparse(source, events=('start', 'end'))

        for event, elem in context:
            if event == 'start':
                depth += 1
                if root is None:
                    root = elem

                tag = elem.tag
                ln = _local(tag)
                ns = _prefix(tag)

                # Building / BuildingPart
                if (ln == 'Building' or ln == 'BuildingPart') and _is_bldg_ns(ns):
                    has_buildings = True
                    if bldg is not None:
                        bldg_stack.append(bldg)
                    bldg = _BuildingCtx()

                # LOD surface inside building
                if bldg is not None and _is_bldg_ns(ns):
                    p = _LOD_PRIORITIES.get(ln)
                    if p is not None:
                        bldg.lod_priority = p
                        if p not in bldg.by_lod:
                            bldg.by_lod[p] = []

                # Polygon / Triangle
                if ln == 'Polygon':
                    current_face_id = _get_gml_id(elem.attrib)
                elif ln == 'Triangle':
                    current_face_id = ''

                # Geometry
                if ln == 'exterior':
                    in_exterior = True
                if ln == 'LinearRing':
                    current_ring_id = _get_gml_id(elem.attrib)
                if ln == 'posList':
                    in_pos_list = True
                    pos_list_buf.clear()

                # Appearance — ParameterizedTexture
                if ln == 'ParameterizedTexture':
                    in_param_tex = True
                    param_tex_uri = ''
                if ln == 'imageURI' and in_param_tex:
                    in_image_uri = True
                    image_uri_buf.clear()
                if ln == 'textureCoordinates' and in_param_tex:
                    in_tex_coords = True
                    ring = elem.get('ring', '')
                    if ring.startswith('#'):
                        ring = ring[1:]
                    tex_coord_ring = ring
                    tex_coord_buf.clear()

                # Appearance — X3DMaterial
                if ln == 'X3DMaterial':
                    in_x3d_mat = True
                    diffuse_buf.clear()
                    mat_targets.clear()
                if ln == 'diffuseColor' and in_x3d_mat:
                    in_diffuse = True
                    diffuse_buf.clear()
                if ln == 'target' and in_x3d_mat and 'appearance' in ns:
                    in_mat_target = True
                    mat_target_buf.clear()

            else:  # event == 'end'
                depth -= 1
                tag = elem.tag
                ln = _local(tag)
                ns = _prefix(tag)

                # Accumulate text content for active collectors
                text = elem.text or ''
                tail = elem.tail or ''

                if in_pos_list and ln == 'posList':
                    if text.strip():
                        pos_list_buf.append(text.strip())

                if in_image_uri and ln == 'imageURI':
                    if text.strip():
                        image_uri_buf.append(text.strip())

                if in_tex_coords and ln == 'textureCoordinates':
                    if text.strip():
                        tex_coord_buf.append(text.strip())

                if in_diffuse and ln == 'diffuseColor':
                    if text.strip():
                        diffuse_buf.append(text.strip())

                if in_mat_target and ln == 'target' and 'appearance' in ns:
                    if text.strip():
                        mat_target_buf.append(text.strip())

                # --- Process closed elements ---

                # posList close -> create polygon
                if ln == 'posList' and in_pos_list and in_exterior:
                    raw = _parse_floats(' '.join(pos_list_buf))
                    if len(raw) >= 9:
                        poly = PolygonInput(
                            raw_coords=raw,
                            face_id=current_face_id,
                            ring_id=current_ring_id,
                        )
                        if bldg is not None:
                            bldg.all_polys.append(poly)
                            if bldg.lod_priority >= 0:
                                bldg.by_lod[bldg.lod_priority].append(poly)
                        elif not has_buildings:
                            result.polygons.append(poly)
                            result.polygon_count += 1
                            if on_progress and result.polygon_count % 5000 == 0:
                                on_progress(result.polygon_count)
                    in_pos_list = False

                if ln == 'exterior':
                    in_exterior = False

                # LOD surface close
                if bldg is not None and _is_bldg_ns(ns) and ln in _LOD_PRIORITIES:
                    bldg.lod_priority = -1

                # Building close -> flush
                if (ln == 'Building' or ln == 'BuildingPart') and _is_bldg_ns(ns):
                    if bldg is not None:
                        for p in bldg.flush():
                            result.polygons.append(p)
                            result.polygon_count += 1
                        if on_progress and result.polygon_count % 5000 == 0:
                            on_progress(result.polygon_count)
                        bldg = bldg_stack.pop() if bldg_stack else None

                # imageURI close
                if ln == 'imageURI' and in_image_uri:
                    param_tex_uri = ' '.join(image_uri_buf).strip()
                    in_image_uri = False

                # textureCoordinates close
                if ln == 'textureCoordinates' and in_tex_coords:
                    if tex_coord_ring and param_tex_uri:
                        uvs = _parse_floats(' '.join(tex_coord_buf))
                        if len(uvs) >= 4:
                            result.texture_map[tex_coord_ring] = TextureEntry(
                                image_uri=param_tex_uri, uv_coords=uvs,
                            )
                    in_tex_coords = False

                # ParameterizedTexture close
                if ln == 'ParameterizedTexture':
                    in_param_tex = False
                    param_tex_uri = ''

                # X3DMaterial target close
                if ln == 'target' and in_mat_target and 'appearance' in ns:
                    fid = ' '.join(mat_target_buf).strip()
                    if fid.startswith('#'):
                        fid = fid[1:]
                    if fid:
                        mat_targets.append(fid)
                    in_mat_target = False

                # diffuseColor close
                if ln == 'diffuseColor' and in_diffuse:
                    in_diffuse = False

                # X3DMaterial close
                if ln == 'X3DMaterial' and in_x3d_mat:
                    parts = _parse_floats(' '.join(diffuse_buf))
                    if len(parts) >= 3:
                        for fid in mat_targets:
                            result.color_map[fid] = ColorEntry(
                                r=parts[0], g=parts[1], b=parts[2],
                            )
                    in_x3d_mat = False
                    mat_targets.clear()

                # Free memory: clear children of root-level elements
                if depth == 1 and root is not None:
                    root.remove(elem)

    except ET.ParseError as e:
        if result.polygon_count == 0:
            raise ValueError(f'XML parse error: {e}') from e
        # Partial parse is OK — return what we got

    return result
