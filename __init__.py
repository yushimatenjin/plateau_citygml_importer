"""PLATEAU CityGML Importer for Blender — import Japanese city models."""

bl_info = {
    'name': 'PLATEAU CityGML Importer',
    'author': 'PLATEAU GML 3D Viewer Project',
    'version': (1, 0, 0),
    'blender': (4, 0, 0),
    'location': 'File > Import > PLATEAU CityGML',
    'description': 'Import PLATEAU CityGML files (.gml/.xml/.zip) with category filtering, LOD selection, and texture support',
    'category': 'Import-Export',
}


def register():
    import bpy
    from .operators import CLASSES, menu_func_import

    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)


def unregister():
    import bpy
    from .operators import CLASSES, menu_func_import

    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == '__main__':
    register()
