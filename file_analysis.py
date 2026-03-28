"""Analyze and filter GML file lists by category and LOD."""

from .constants import (
    CATEGORY_ORDER,
    PLATEAU_CATEGORIES,
    get_category_from_filename,
    get_category_from_path,
    get_lod_from_path,
)


class CategoryInfo:
    __slots__ = ('key', 'label', 'paths')

    def __init__(self, key: str, label: str, paths: list[str]):
        self.key = key
        self.label = label
        self.paths = paths


class LodInfo:
    __slots__ = ('key', 'paths')

    def __init__(self, key: str, paths: list[str]):
        self.key = key
        self.paths = paths


class AnalysisResult:
    __slots__ = ('categories', 'lod_levels', 'has_structure')

    def __init__(
        self,
        categories: list[CategoryInfo],
        lod_levels: list[LodInfo],
        has_structure: bool,
    ):
        self.categories = categories
        self.lod_levels = lod_levels
        self.has_structure = has_structure


def _filename(path: str) -> str:
    parts = path.replace('\\', '/').rsplit('/', 1)
    return parts[-1] if parts else path


def analyze_files(paths: list[str]) -> AnalysisResult:
    """Detect categories and LOD levels present in a list of GML paths."""
    category_map: dict[str, list[str]] = {}
    lod_map: dict[str, list[str]] = {}

    for path in paths:
        name = _filename(path)
        category = get_category_from_path(path) or get_category_from_filename(name)
        if category:
            category_map.setdefault(category, []).append(path)

        lod = get_lod_from_path(path) or get_lod_from_path(name)
        if lod:
            lod_map.setdefault(lod, []).append(path)

    categories = sorted(
        [
            CategoryInfo(
                key=k,
                label=PLATEAU_CATEGORIES.get(k, k),
                paths=v,
            )
            for k, v in category_map.items()
        ],
        key=lambda c: CATEGORY_ORDER.index(c.key) if c.key in CATEGORY_ORDER else 999,
    )

    lod_levels = sorted(
        [LodInfo(key=k, paths=v) for k, v in lod_map.items()],
        key=lambda l: l.key,
    )

    return AnalysisResult(
        categories=categories,
        lod_levels=lod_levels,
        has_structure=len(categories) > 0 or len(lod_levels) > 1,
    )


def filter_files(
    paths: list[str],
    categories: list[CategoryInfo],
    lod_levels: list[LodInfo],
    selected_categories: set[str],
    selected_lods: set[str],
    category_limits: dict[str, int],
    lod_only_mode: bool = False,
) -> list[str]:
    """Filter paths by selected categories, LODs, limits, and LOD-only mode."""

    # Precompute which categories contain LOD-tagged files (for "only" mode)
    categories_with_lod: set[str] | None = None
    if lod_only_mode and lod_levels:
        categories_with_lod = set()
        for cat in categories:
            for p in cat.paths:
                name = _filename(p)
                if get_lod_from_path(p) or get_lod_from_path(name):
                    categories_with_lod.add(cat.key)
                    break

    # First pass: filter by category & LOD selection
    filtered: list[str] = []
    for path in paths:
        name = _filename(path)

        if categories:
            cat = get_category_from_path(path) or get_category_from_filename(name)
            if cat and cat not in selected_categories:
                continue

        if lod_levels:
            lod = get_lod_from_path(path) or get_lod_from_path(name)
            if lod and lod not in selected_lods:
                continue
            # "only" mode: exclude non-LOD files in categories that have LOD variants
            if not lod and categories_with_lod is not None:
                cat = get_category_from_path(path) or get_category_from_filename(name)
                if cat and cat in categories_with_lod:
                    continue

        filtered.append(path)

    # Second pass: apply per-category limits
    if category_limits:
        counters: dict[str, int] = {}
        limited: list[str] = []
        for path in filtered:
            name = _filename(path)
            cat = (
                get_category_from_path(path)
                or get_category_from_filename(name)
                or 'other'
            )
            limit = category_limits.get(cat)
            if limit is not None:
                cur = counters.get(cat, 0)
                if cur >= limit:
                    continue
                counters[cat] = cur + 1
            limited.append(path)
        filtered = limited

    return filtered
