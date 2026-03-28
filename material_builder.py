"""Blender material creation — Principled BSDF with texture/color support."""

from __future__ import annotations

import os
import tempfile
from typing import TYPE_CHECKING

import bpy

if TYPE_CHECKING:
    from .gml_parser import ColorEntry, TextureEntry


class MaterialCache:
    """Deduplicates materials by key across an import session."""

    def __init__(self) -> None:
        self._cache: dict[str, bpy.types.Material] = {}

    def get(self, key: str) -> bpy.types.Material | None:
        mat = self._cache.get(key)
        # Verify the material still exists in bpy.data
        if mat is not None and mat.name not in bpy.data.materials:
            del self._cache[key]
            return None
        return mat

    def put(self, key: str, mat: bpy.types.Material) -> None:
        self._cache[key] = mat


def _create_principled_material(name: str) -> tuple[bpy.types.Material, bpy.types.ShaderNode]:
    """Create a new material with Principled BSDF and return (material, bsdf_node)."""
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    # The default Principled BSDF node
    bsdf = nodes.get('Principled BSDF')
    if bsdf is None:
        bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    return mat, bsdf


def _resolve_texture_path(
    image_uri: str,
    zip_session=None,
    gml_path: str = '',
) -> str | None:
    """Resolve a texture image URI to a local file path.

    If *zip_session* is provided, extract the image to a temp file.
    Otherwise, resolve relative to *gml_path*.
    """
    if zip_session is not None:
        data = zip_session.read_image(image_uri, gml_path)
        if data is not None:
            ext = os.path.splitext(image_uri)[1] or '.png'
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
            tmp.write(data)
            tmp.close()
            return tmp.name
        return None

    # Filesystem: resolve relative to GML directory
    if gml_path:
        gml_dir = os.path.dirname(gml_path)
        candidate = os.path.normpath(os.path.join(gml_dir, image_uri))
        if os.path.isfile(candidate):
            return candidate

    # Try as absolute path
    if os.path.isfile(image_uri):
        return image_uri

    return None


def get_or_create_material(
    mat_key: str,
    texture_map: dict[str, 'TextureEntry'] | None = None,
    color_map: dict[str, 'ColorEntry'] | None = None,
    material_cache: MaterialCache | None = None,
    zip_session=None,
    gml_path: str = '',
) -> bpy.types.Material:
    """Get or create a Blender material for the given key.

    Material key format:
    - ``'default'`` → grey Principled BSDF
    - ``'tex:<imageURI>'`` → textured material
    - ``'col:r,g,b'`` → solid color material
    """
    if material_cache is not None:
        cached = material_cache.get(mat_key)
        if cached is not None:
            return cached

    if mat_key.startswith('tex:'):
        image_uri = mat_key[4:]
        mat, bsdf = _create_principled_material(f'PLATEAU_Tex_{os.path.basename(image_uri)}')

        # Load texture image
        tex_path = _resolve_texture_path(image_uri, zip_session, gml_path)
        if tex_path is not None:
            try:
                img = bpy.data.images.load(tex_path, check_existing=True)
                img.pack()
                # Clean up temp file if from ZIP
                if zip_session is not None:
                    try:
                        os.unlink(tex_path)
                    except OSError:
                        pass

                # Create Image Texture node
                nodes = mat.node_tree.nodes
                links = mat.node_tree.links
                tex_node = nodes.new('ShaderNodeTexImage')
                tex_node.image = img
                tex_node.location = (-300, 300)
                links.new(tex_node.outputs['Color'], bsdf.inputs['Base Color'])
            except Exception:
                # Fallback to default grey
                bsdf.inputs['Base Color'].default_value = (0.7, 0.7, 0.7, 1.0)
        else:
            bsdf.inputs['Base Color'].default_value = (0.7, 0.7, 0.7, 1.0)

    elif mat_key.startswith('col:'):
        parts = mat_key[4:].split(',')
        r, g, b = float(parts[0]), float(parts[1]), float(parts[2])
        mat, bsdf = _create_principled_material(f'PLATEAU_Color_{mat_key[4:]}')
        bsdf.inputs['Base Color'].default_value = (r, g, b, 1.0)

    else:
        mat, bsdf = _create_principled_material('PLATEAU_Default')
        bsdf.inputs['Base Color'].default_value = (0.7, 0.7, 0.7, 1.0)

    if material_cache is not None:
        material_cache.put(mat_key, mat)

    return mat
