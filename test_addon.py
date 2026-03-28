"""Standalone test for the PLATEAU Blender addon (no Blender required).

Tests all pure-Python modules: constants, file_analysis, gml_parser, zip_handler.
"""

import ast
import importlib
import io
import os
import sys

# Make the addon directory importable as a package named 'plateau_blender_addon'
addon_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(addon_dir)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)
# Map 'plateau_blender_addon' to this directory (handles hyphen in dir name)
import importlib
import types
_pkg = types.ModuleType('plateau_blender_addon')
_pkg.__path__ = [addon_dir]
_pkg.__package__ = 'plateau_blender_addon'
sys.modules['plateau_blender_addon'] = _pkg

# Stub Blender modules so imports don't fail
for mod in [
    'bpy', 'bpy.props', 'bpy.types', 'bpy_extras', 'bpy_extras.io_utils',
    'bmesh', 'mathutils', 'mathutils.geometry',
]:
    sys.modules[mod] = type(sys)(mod)

# Need to add fake attributes for bpy.props
import bpy.props as _bp
for attr in ['BoolProperty', 'EnumProperty', 'IntProperty', 'StringProperty', 'CollectionProperty']:
    setattr(_bp, attr, lambda **kw: None)
import bpy.types as _bt
_bt.Operator = type('Operator', (), {})
_bt.OperatorFileListElement = type('OperatorFileListElement', (), {})
_bt.TOPBAR_MT_file_import = type('TOPBAR_MT_file_import', (), {'append': lambda s, f: None, 'remove': lambda s, f: None})
import bpy_extras.io_utils as _bio
_bio.ImportHelper = type('ImportHelper', (), {})


def test_syntax():
    files = [
        '__init__.py', 'constants.py', 'file_analysis.py', 'gml_parser.py',
        'geometry_builder.py', 'material_builder.py', 'zip_handler.py', 'operators.py',
    ]
    for f in files:
        with open(f, encoding='utf-8') as fh:
            ast.parse(fh.read(), filename=f)
    print(f"[PASS] Syntax OK: {len(files)} files")


def test_constants():
    from plateau_blender_addon.constants import (
        PLATEAU_CATEGORIES, CATEGORY_ORDER,
        get_lod_from_path, get_category_from_path, get_category_from_filename,
    )
    assert len(PLATEAU_CATEGORIES) == 14
    assert len(CATEGORY_ORDER) == 14

    # LOD detection
    assert get_lod_from_path('53392546_bldg_lod2.gml') == 'lod2'
    assert get_lod_from_path('/udx/bldg/lod1/test.gml') == 'lod1'
    assert get_lod_from_path('citygml_2_op.gml') == 'lod2'
    assert get_lod_from_path('random.gml') is None

    # Category detection
    assert get_category_from_path('/udx/bldg/53392546.gml') == 'bldg'
    assert get_category_from_path('/udx/dem/mesh.gml') == 'dem'
    assert get_category_from_filename('53392546_bldg_lod2.gml') == 'bldg'
    assert get_category_from_filename('random.gml') is None

    print("[PASS] constants")


def test_zip_filters():
    from plateau_blender_addon.zip_handler import is_gml_entry, is_image_entry

    assert is_gml_entry('udx/bldg/53392546_bldg_lod2.gml')
    assert not is_gml_entry('codelists/foo.gml')
    assert not is_gml_entry('schemas/bar.xml')
    assert not is_gml_entry('metadata.xml')
    assert is_gml_entry('53392546_bldg.xml')
    assert is_image_entry('appearance/tex.jpg')
    assert not is_image_entry('foo.gml')

    print("[PASS] zip_handler filters")


def test_gml_building():
    from plateau_blender_addon.gml_parser import extract_polygons

    gml = """<?xml version="1.0" encoding="UTF-8"?>
<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0"
                xmlns:bldg="http://www.opengis.net/citygml/building/2.0"
                xmlns:gml="http://www.opengis.net/gml">
  <core:cityObjectMember>
    <bldg:Building gml:id="bldg1">
      <bldg:lod1Solid>
        <gml:Solid><gml:exterior><gml:CompositeSurface>
          <gml:surfaceMember>
            <gml:Polygon gml:id="poly1">
              <gml:exterior>
                <gml:LinearRing gml:id="ring1">
                  <gml:posList>35.68 139.76 10 35.68 139.77 10 35.69 139.77 10 35.69 139.76 10 35.68 139.76 10</gml:posList>
                </gml:LinearRing>
              </gml:exterior>
            </gml:Polygon>
          </gml:surfaceMember>
        </gml:CompositeSurface></gml:exterior></gml:Solid>
      </bldg:lod1Solid>
    </bldg:Building>
  </core:cityObjectMember>
</core:CityModel>"""

    r = extract_polygons(io.StringIO(gml))
    assert r.polygon_count == 1, f"Expected 1, got {r.polygon_count}"
    assert len(r.polygons[0].raw_coords) == 15

    print(f"[PASS] gml_parser (building): {r.polygon_count} polygon")


def test_gml_dem():
    from plateau_blender_addon.gml_parser import extract_polygons

    gml = """<?xml version="1.0" encoding="UTF-8"?>
<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0"
                xmlns:dem="http://www.opengis.net/citygml/relief/2.0"
                xmlns:gml="http://www.opengis.net/gml">
  <core:cityObjectMember>
    <dem:ReliefFeature>
      <dem:reliefComponent><dem:TINRelief><dem:tin>
        <gml:TriangulatedSurface><gml:trianglePatches>
          <gml:Triangle>
            <gml:exterior><gml:LinearRing>
              <gml:posList>35.0 139.0 5 35.1 139.0 6 35.0 139.1 7 35.0 139.0 5</gml:posList>
            </gml:LinearRing></gml:exterior>
          </gml:Triangle>
          <gml:Triangle>
            <gml:exterior><gml:LinearRing>
              <gml:posList>35.1 139.0 6 35.1 139.1 8 35.0 139.1 7 35.1 139.0 6</gml:posList>
            </gml:LinearRing></gml:exterior>
          </gml:Triangle>
        </gml:trianglePatches></gml:TriangulatedSurface>
      </dem:tin></dem:TINRelief></dem:reliefComponent>
    </dem:ReliefFeature>
  </core:cityObjectMember>
</core:CityModel>"""

    r = extract_polygons(io.StringIO(gml))
    assert r.polygon_count == 2, f"Expected 2, got {r.polygon_count}"

    print(f"[PASS] gml_parser (DEM): {r.polygon_count} triangles")


def test_gml_appearance():
    from plateau_blender_addon.gml_parser import extract_polygons

    gml = """<?xml version="1.0" encoding="UTF-8"?>
<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0"
                xmlns:bldg="http://www.opengis.net/citygml/building/2.0"
                xmlns:gml="http://www.opengis.net/gml"
                xmlns:app="http://www.opengis.net/citygml/appearance/2.0">
  <core:cityObjectMember>
    <bldg:Building gml:id="b1">
      <bldg:lod2MultiSurface>
        <gml:MultiSurface><gml:surfaceMember>
          <gml:Polygon gml:id="face1">
            <gml:exterior>
              <gml:LinearRing gml:id="ring1">
                <gml:posList>35.68 139.76 10 35.68 139.77 10 35.69 139.77 10 35.68 139.76 10</gml:posList>
              </gml:LinearRing>
            </gml:exterior>
          </gml:Polygon>
        </gml:surfaceMember></gml:MultiSurface>
      </bldg:lod2MultiSurface>
    </bldg:Building>
  </core:cityObjectMember>
  <app:appearanceMember>
    <app:Appearance>
      <app:surfaceDataMember>
        <app:ParameterizedTexture>
          <app:imageURI>textures/wall.jpg</app:imageURI>
          <app:target><app:TexCoordList>
            <app:textureCoordinates ring="#ring1">0 0 1 0 1 1 0 1 0 0</app:textureCoordinates>
          </app:TexCoordList></app:target>
        </app:ParameterizedTexture>
      </app:surfaceDataMember>
      <app:surfaceDataMember>
        <app:X3DMaterial>
          <app:diffuseColor>0.8 0.2 0.1</app:diffuseColor>
          <app:target>#face1</app:target>
        </app:X3DMaterial>
      </app:surfaceDataMember>
    </app:Appearance>
  </app:appearanceMember>
</core:CityModel>"""

    r = extract_polygons(io.StringIO(gml))
    assert r.polygon_count == 1
    assert 'ring1' in r.texture_map, f"keys: {list(r.texture_map.keys())}"
    assert r.texture_map['ring1'].image_uri == 'textures/wall.jpg'
    assert len(r.texture_map['ring1'].uv_coords) == 10
    assert 'face1' in r.color_map
    assert abs(r.color_map['face1'].r - 0.8) < 0.01

    print(f"[PASS] gml_parser (appearance): tex={len(r.texture_map)} col={len(r.color_map)}")


def test_gml_lod_priority():
    """When both lod1 and lod2 exist, lod2 should be selected."""
    from plateau_blender_addon.gml_parser import extract_polygons

    gml = """<?xml version="1.0" encoding="UTF-8"?>
<core:CityModel xmlns:core="http://www.opengis.net/citygml/2.0"
                xmlns:bldg="http://www.opengis.net/citygml/building/2.0"
                xmlns:gml="http://www.opengis.net/gml">
  <core:cityObjectMember>
    <bldg:Building gml:id="b1">
      <bldg:lod1Solid>
        <gml:Solid><gml:exterior><gml:CompositeSurface>
          <gml:surfaceMember>
            <gml:Polygon gml:id="lod1_poly">
              <gml:exterior><gml:LinearRing>
                <gml:posList>35.0 139.0 0 35.0 139.1 0 35.1 139.1 0 35.0 139.0 0</gml:posList>
              </gml:LinearRing></gml:exterior>
            </gml:Polygon>
          </gml:surfaceMember>
        </gml:CompositeSurface></gml:exterior></gml:Solid>
      </bldg:lod1Solid>
      <bldg:lod2MultiSurface>
        <gml:MultiSurface>
          <gml:surfaceMember>
            <gml:Polygon gml:id="lod2_poly1">
              <gml:exterior><gml:LinearRing>
                <gml:posList>35.0 139.0 0 35.0 139.1 0 35.1 139.1 0 35.0 139.0 0</gml:posList>
              </gml:LinearRing></gml:exterior>
            </gml:Polygon>
          </gml:surfaceMember>
          <gml:surfaceMember>
            <gml:Polygon gml:id="lod2_poly2">
              <gml:exterior><gml:LinearRing>
                <gml:posList>35.0 139.0 10 35.0 139.1 10 35.1 139.1 10 35.0 139.0 10</gml:posList>
              </gml:LinearRing></gml:exterior>
            </gml:Polygon>
          </gml:surfaceMember>
        </gml:MultiSurface>
      </bldg:lod2MultiSurface>
    </bldg:Building>
  </core:cityObjectMember>
</core:CityModel>"""

    r = extract_polygons(io.StringIO(gml))
    # Should pick lod2MultiSurface (2 polygons) over lod1Solid (1 polygon)
    assert r.polygon_count == 2, f"Expected 2 (lod2), got {r.polygon_count}"

    print(f"[PASS] gml_parser (LOD priority): {r.polygon_count} polygons from LOD2")


def test_file_analysis():
    from plateau_blender_addon.file_analysis import analyze_files, filter_files

    paths = [
        'udx/bldg/53392546_bldg_lod1.gml',
        'udx/bldg/53392546_bldg_lod2.gml',
        'udx/dem/53392546_dem.gml',
        'udx/tran/53392546_tran_lod1.gml',
    ]
    analysis = analyze_files(paths)
    cats = {c.key for c in analysis.categories}
    assert cats == {'bldg', 'dem', 'tran'}, cats
    lods = {l.key for l in analysis.lod_levels}
    assert 'lod1' in lods and 'lod2' in lods

    # Filter: exclude LOD2
    filtered = filter_files(
        paths, analysis.categories, analysis.lod_levels,
        {'bldg', 'dem', 'tran'}, {'lod0', 'lod1'}, {},
    )
    assert 'udx/bldg/53392546_bldg_lod2.gml' not in filtered
    assert 'udx/bldg/53392546_bldg_lod1.gml' in filtered
    assert len(filtered) == 3

    # Filter: per-category limit
    filtered2 = filter_files(
        paths, analysis.categories, analysis.lod_levels,
        {'bldg', 'dem', 'tran'}, {'lod0', 'lod1', 'lod2'}, {'bldg': 1},
    )
    bldg_files = [p for p in filtered2 if 'bldg' in p]
    assert len(bldg_files) == 1

    # Filter: LOD-only mode
    filtered3 = filter_files(
        paths, analysis.categories, analysis.lod_levels,
        {'bldg', 'dem', 'tran'}, {'lod2'}, {}, lod_only_mode=True,
    )
    assert 'udx/bldg/53392546_bldg_lod2.gml' in filtered3
    assert 'udx/bldg/53392546_bldg_lod1.gml' not in filtered3

    print(f"[PASS] file_analysis: {len(analysis.categories)} cats, {len(analysis.lod_levels)} lods")


if __name__ == '__main__':
    test_syntax()
    test_constants()
    test_zip_filters()
    test_gml_building()
    test_gml_dem()
    test_gml_appearance()
    test_gml_lod_priority()
    test_file_analysis()
    print()
    print("All tests passed!")
