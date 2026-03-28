"""ZIP file handling for PLATEAU CityGML archives using Python's zipfile stdlib."""

from __future__ import annotations

import os
import re
import zipfile
from dataclasses import dataclass, field

IMAGE_EXTS = frozenset(('.jpg', '.jpeg', '.png', '.gif', '.tif', '.tiff'))

# Directories to skip
_SKIP_DIRS = ('codelists/', 'schemas/', 'codelists\\', 'schemas\\')


def is_gml_entry(path: str) -> bool:
    """Check if a ZIP entry path is a GML/XML file worth importing."""
    lower = path.lower()
    if not (lower.endswith('.gml') or lower.endswith('.xml')):
        return False
    # Skip metadata directories
    for skip in _SKIP_DIRS:
        if skip in lower:
            return False
    # For .xml files, only accept those starting with a digit (standard PLATEAU naming)
    if lower.endswith('.xml'):
        filename = path.replace('\\', '/').rsplit('/', 1)[-1]
        if not filename or not filename[0].isdigit():
            return False
    return True


def is_image_entry(path: str) -> bool:
    """Check if a ZIP entry path is a texture image."""
    ext = os.path.splitext(path)[1].lower()
    return ext in IMAGE_EXTS


@dataclass
class ZipContents:
    gml_entries: list[str] = field(default_factory=list)
    image_entries: set[str] = field(default_factory=set)


def list_zip_contents(path: str) -> ZipContents:
    """Scan a ZIP file and return categorized entries."""
    contents = ZipContents()
    with zipfile.ZipFile(path, 'r') as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            entry_path = info.filename
            if is_gml_entry(entry_path):
                contents.gml_entries.append(entry_path)
            elif is_image_entry(entry_path):
                contents.image_entries.add(entry_path)
    return contents


class ZipSession:
    """Context manager for efficient multi-file extraction from a ZIP.

    Keeps the ZipFile handle open for the duration of the import session
    so that multiple reads don't re-open the archive each time.
    """

    def __init__(self, path: str):
        self._path = path
        self._zf: zipfile.ZipFile | None = None
        self._namelist: set[str] | None = None

    def __enter__(self) -> 'ZipSession':
        self._zf = zipfile.ZipFile(self._path, 'r')
        self._namelist = set(self._zf.namelist())
        return self

    def __exit__(self, *args) -> None:
        if self._zf:
            self._zf.close()
            self._zf = None
        self._namelist = None

    def read_gml(self, entry_path: str) -> bytes | None:
        """Read a GML entry as bytes."""
        if self._zf is None:
            return None
        try:
            return self._zf.read(entry_path)
        except (KeyError, zipfile.BadZipFile):
            return None

    def read_image(self, image_uri: str, gml_path: str = '') -> bytes | None:
        """Resolve and read a texture image from the ZIP.

        Tries to match the image_uri relative to the GML file's directory
        within the ZIP, then falls back to a global search.
        """
        if self._zf is None or self._namelist is None:
            return None

        # Normalize separators
        image_uri_norm = image_uri.replace('\\', '/')
        gml_path_norm = gml_path.replace('\\', '/')

        # Try relative to GML directory
        if gml_path_norm:
            gml_dir = gml_path_norm.rsplit('/', 1)[0] if '/' in gml_path_norm else ''
            if gml_dir:
                candidate = gml_dir + '/' + image_uri_norm
                # Normalize /../ etc.
                candidate = _normalize_zip_path(candidate)
                if candidate in self._namelist:
                    return self._safe_read(candidate)

        # Try as-is
        if image_uri_norm in self._namelist:
            return self._safe_read(image_uri_norm)

        # Fuzzy match: find entry ending with the image filename
        image_basename = image_uri_norm.rsplit('/', 1)[-1].lower()
        for entry in self._namelist:
            entry_name = entry.replace('\\', '/').rsplit('/', 1)[-1].lower()
            if entry_name == image_basename:
                return self._safe_read(entry)

        return None

    def _safe_read(self, entry_path: str) -> bytes | None:
        if self._zf is None:
            return None
        try:
            return self._zf.read(entry_path)
        except (KeyError, zipfile.BadZipFile):
            return None


def _normalize_zip_path(path: str) -> str:
    """Normalize a ZIP entry path (resolve ../ segments)."""
    parts = path.split('/')
    result: list[str] = []
    for part in parts:
        if part == '..':
            if result:
                result.pop()
        elif part and part != '.':
            result.append(part)
    return '/'.join(result)
