"""PLATEAU CityGML Importer for Blender — import Japanese city models."""

bl_info = {
    'name': 'PLATEAU CityGML Importer',
    'author': 'PLATEAU GML 3D Viewer Project',
    'version': (1, 1, 0),
    'blender': (4, 0, 0),
    'location': 'File > Import > PLATEAU CityGML',
    'description': 'Import PLATEAU CityGML files (.gml/.xml/.zip) with category filtering, LOD selection, texture support, and cloud catalog browser',
    'category': 'Import-Export',
}


def register():
    import bpy
    from .operators import CLASSES, menu_func_import
    from .catalog_operator import CATALOG_CLASSES, menu_func_catalog

    for cls in CLASSES + CATALOG_CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_import)
    bpy.types.TOPBAR_MT_file_import.append(menu_func_catalog)


def unregister():
    import bpy
    from .operators import CLASSES, menu_func_import
    from .catalog_operator import CATALOG_CLASSES, menu_func_catalog

    bpy.types.TOPBAR_MT_file_import.remove(menu_func_catalog)
    bpy.types.TOPBAR_MT_file_import.remove(menu_func_import)
    for cls in reversed(CLASSES + CATALOG_CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == '__main__':
    register()
