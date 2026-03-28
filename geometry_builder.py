"""Transform GML coordinates and build Blender mesh objects.

Key optimization: passes N-gon faces directly to Blender instead of
triangulating in Python.  Blender's C-side handles triangulation much
faster than ``tessellate_polygon`` called per-polygon from Python.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import bpy

if TYPE_CHECKING:
    from .gml_parser import ExtractedData, PolygonInput
    from .material_builder import MaterialCache


# ---------------------------------------------------------------------------
# Coordinate system offset
# ---------------------------------------------------------------------------

class LatLonOffset:
    __slots__ = ('ref_lat', 'ref_lon')

    def __init__(self, ref_lat: float, ref_lon: float):
        self.ref_lat = ref_lat
        self.ref_lon = ref_lon


class PlaneOffset:
    __slots__ = ('x', 'y', 'z')

    def __init__(self, x: float, y: float, z: float):
        self.x = x
        self.y = y
        self.z = z


Offset = LatLonOffset | PlaneOffset


def detect_offset(coords: list[float], existing: Offset | None) -> Offset | None:
    if existing is not None:
        return existing
    if len(coords) < 3:
        return None
    v1, v2 = coords[0], coords[1]
    if 20 <= v1 <= 50 and 120 <= v2 <= 150:
        return LatLonOffset(ref_lat=v1, ref_lon=v2)
    return PlaneOffset(x=coords[0], y=coords[1], z=coords[2])


def transform_coords(raw: list[float], offset: Offset) -> list[tuple[float, float, float]]:
    """Transform raw GML coords to Blender Z-up meters."""
    verts: list[tuple[float, float, float]] = []
    is_ll = isinstance(offset, LatLonOffset)

    for i in range(0, len(raw) - 2, 3):
        x, y, z = raw[i], raw[i + 1], raw[i + 2]
        if is_ll:
            d_lat = x - offset.ref_lat
            d_lon = y - offset.ref_lon
            verts.append((
                d_lon * 111320.0 * math.cos(math.radians(offset.ref_lat)),
                d_lat * 111320.0,
                z,
            ))
        else:
            verts.append((x - offset.x, y - offset.y, z - offset.z))

    return verts


def remove_closing_vertex(verts: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    if len(verts) > 3:
        a, b = verts[0], verts[-1]
        if abs(a[0] - b[0]) < 1e-5 and abs(a[1] - b[1]) < 1e-5 and abs(a[2] - b[2]) < 1e-5:
            return verts[:-1]
    return verts


# ---------------------------------------------------------------------------
# Mesh building — N-gon direct (no Python-side triangulation)
# ---------------------------------------------------------------------------

def build_blender_mesh(
    extracted: 'ExtractedData',
    name: str = 'CityGML',
    offset: Offset | None = None,
    skip_textures: bool = False,
    collection: bpy.types.Collection | None = None,
    material_cache: 'MaterialCache | None' = None,
    zip_session=None,
    gml_path: str = '',
) -> bpy.types.Object | None:
    from .material_builder import MaterialCache, get_or_create_material

    if material_cache is None:
        material_cache = MaterialCache()

    if not extracted.polygons:
        return None

    local_offset = offset
    texture_map = extracted.texture_map
    color_map = extracted.color_map

    # --- Accumulate all geometry ---
    all_verts: list[tuple[float, float, float]] = []
    all_faces: list[tuple[int, ...]] = []
    face_mat_keys: list[str] = []
    # UV data per face: list of (u,v) per vertex, or None
    face_uvs: list[list[tuple[float, float]] | None] = []

    for poly in extracted.polygons:
        if local_offset is None:
            local_offset = detect_offset(poly.raw_coords, None)
        if local_offset is None:
            continue

        verts = transform_coords(poly.raw_coords, local_offset)
        verts = remove_closing_vertex(verts)
        n = len(verts)
        if n < 3:
            continue

        # Material
        mat_key = 'default'
        uv_data: list[tuple[float, float]] | None = None

        if not skip_textures and poly.ring_id and poly.ring_id in texture_map:
            tex = texture_map[poly.ring_id]
            mat_key = 'tex:' + tex.image_uri
            uv_raw = tex.uv_coords
            n_uv = len(uv_raw) // 2
            if n_uv == n + 1:
                uv_raw = uv_raw[:n * 2]
                n_uv = n
            if n_uv == n:
                uv_data = [(uv_raw[j * 2], uv_raw[j * 2 + 1]) for j in range(n)]
        elif poly.face_id and poly.face_id in color_map:
            c = color_map[poly.face_id]
            mat_key = f'col:{c.r},{c.g},{c.b}'

        # N-gon face (single face per polygon — Blender triangulates internally)
        base = len(all_verts)
        all_verts.extend(verts)
        all_faces.append(tuple(range(base, base + n)))
        face_mat_keys.append(mat_key)
        face_uvs.append(uv_data)

    if not all_faces:
        return None

    # --- Material index mapping ---
    unique_keys: list[str] = []
    key_to_idx: dict[str, int] = {}
    for k in face_mat_keys:
        if k not in key_to_idx:
            key_to_idx[k] = len(unique_keys)
            unique_keys.append(k)

    # --- Create mesh ---
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(all_verts, [], all_faces)

    # Materials
    for mk in unique_keys:
        bl_mat = get_or_create_material(
            mk,
            texture_map=texture_map,
            color_map=color_map,
            material_cache=material_cache,
            zip_session=zip_session,
            gml_path=gml_path,
        )
        mesh.materials.append(bl_mat)

    # Per-face material index
    for fi, face in enumerate(mesh.polygons):
        face.material_index = key_to_idx[face_mat_keys[fi]]

    # UV layer
    has_uv = any(u is not None for u in face_uvs)
    if has_uv:
        uv_layer = mesh.uv_layers.new(name='UVMap')
        for fi, face in enumerate(mesh.polygons):
            fuv = face_uvs[fi]
            for li, loop_idx in enumerate(face.loop_indices):
                if fuv is not None and li < len(fuv):
                    uv_layer.data[loop_idx].uv = fuv[li]
                else:
                    uv_layer.data[loop_idx].uv = (0.0, 0.0)

    mesh.update()
    mesh.validate()

    obj = bpy.data.objects.new(name, mesh)
    target = collection or bpy.context.scene.collection
    target.objects.link(obj)

    return obj
