"""pdf2docx ve python-docx'in karesel döngüleri, aynı sonucu veren hızlı hâlleriyle.

30 sayfalık tablo dökümü 31 sn sürüyordu; süre C kitaplığında değil bu tekrarlardaydı:
- `Table._cells` her `table.cell()` çağrısında bütün tabloyu baştan kurar,
- satır/sütun gruplaması her çift için yeniden `Rect` ve öznitelik okur,
- her hücre sayfanın bütün bloklarını dener.

Çıktı değişmez: `tests/test_hiz.py` yamasız kitaplığın ürettiği belgeyle karşılaştırır. pdf2docx
ya da python-docx yükseltilince o test bakar. Yamalar yalnız bu iki kitaplığın sınıflarına
dokunur; uygulamanın kalanı onları kullanmaz.
"""

from __future__ import annotations

_EPS = 1e-3  # pdf2docx `Element.*_align_with` toleransı
_applied = False


def apply() -> None:
    """Yamaları bir kez uygular (`to_word._import_pdf2docx` çağırır)."""
    global _applied
    if _applied:
        return
    _patch_cells()
    _patch_grouping()
    _patch_layout()
    _applied = True


def _patch_cells() -> None:
    from docx.table import Table, _Cell

    build = Table._cells.fget
    merge = _Cell.merge

    def cells(self):
        cached = self.__dict__.get("_toolia_cells")
        if cached is None:
            cached = self.__dict__["_toolia_cells"] = build(self)
        return cached

    def drop(table) -> None:
        if isinstance(table, Table):
            table.__dict__.pop("_toolia_cells", None)

    def merged(self, other_cell):
        try:
            return merge(self, other_cell)
        finally:  # yarım kalan birleştirme de ızgarayı değiştirmiş olabilir
            drop(self._parent)

    def dropping(method):
        def wrapper(self, *args, **kwargs):
            drop(self)
            return method(self, *args, **kwargs)
        return wrapper

    Table._cells = property(cells)
    Table.add_row = dropping(Table.add_row)
    Table.add_column = dropping(Table.add_column)
    _Cell.merge = merged


def _patch_grouping() -> None:
    from pdf2docx.common.algorithm import graph_bfs
    from pdf2docx.common.Collection import Collection

    def aligned(self, axis: int, factor: float, text_direction: bool) -> list:
        """`group(lambda a, b: a.*_align_with(b, ...))`: kutular bir kez okunur."""
        boxes = []
        for e in self._instances:
            real = bool(e)
            index = 1 - axis if real and text_direction and e.is_vertical_text else axis
            boxes.append((real, index, tuple(e.bbox)))
        graph: list[set[int]] = [set() for _ in boxes]
        for i, (real, index, box) in enumerate(boxes):
            if not real:
                continue
            low, high = box[index], box[index + 2]
            for j in range(i + 1, len(boxes)):
                other_real, _, other = boxes[j]
                if not other_real:
                    continue
                low2, high2 = other[index], other[index + 2]
                length, length2 = high - low, high2 - low2
                total = max(high, high2) - min(low, low2)
                if length + length2 - total + _EPS >= factor * min(length, length2):
                    graph[i].add(j)
                    graph[j].add(i)
        return [self.__class__([self._instances[i] for i in group]) for group in graph_bfs(graph)]

    def group_by_columns(self, factor=0.0, sorted=True, text_direction=False):
        groups = aligned(self, 0, factor, text_direction)
        if sorted:
            index = 3 if text_direction and self.is_vertical_text else 0
            groups.sort(key=lambda group: group.bbox[index])
        return groups

    def group_by_rows(self, factor=0.0, sorted=True, text_direction=False):
        groups = aligned(self, 1, factor, text_direction)
        if sorted:
            index = 0 if text_direction and self.is_vertical_text else 1
            groups.sort(key=lambda group: group.bbox[index])
        return groups

    Collection.group_by_columns = group_by_columns
    Collection.group_by_rows = group_by_rows


def _patch_layout() -> None:
    from pdf2docx.common.Element import Element
    from pdf2docx.layout.Layout import Layout

    main_bbox = Element.get_main_bbox

    def assign_blocks(self, blocks):
        x0, y0, x1, y1 = self.bbox
        for block in blocks:
            bx0, by0, bx1, by1 = block.bbox
            # Ortak alan yok: `contains` da `intersects` de False verirdi.
            if bx0 >= x1 or bx1 <= x0 or by0 >= y1 or by1 <= y0:
                continue
            self._assign_block(block)

    def get_main_bbox(self, e, threshold=0.95):
        if hasattr(e, "bbox"):
            ax0, ay0, ax1, ay1 = self.bbox
            bx0, by0, bx1, by1 = e.bbox
            if ax0 > bx1 or bx0 > ax1 or ay0 > by1 or by0 > ay1:
                return None  # ayrık: kesişim boş
        return main_bbox(self, e, threshold)

    Layout.assign_blocks = assign_blocks
    Element.get_main_bbox = get_main_bbox
