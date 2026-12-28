"""PDF tablolarını okurken ortak sınırlar ve kelime dizini (PDF → Excel, PDF → Markdown).

`find_tables` tek çağrıda dakikalarca sürebilir ve içi kesilemez: sayfa çağrıdan önce ölçülür
(`line_count`), belge toplam süreyle sınırlanır (`Deadline`). Sınır değerleri çağıran modülde
durur; testler onları orada küçültür (GUVENLIK_KURALLARI.md, K5).
"""

from __future__ import annotations

import bisect
import time

import pymupdf

from toolia import proc
from toolia.errors import TooliaError


class Deadline:
    """Toplam süre sınırı; iptal de buradan denetlenir."""

    def __init__(self, seconds: float, message: str) -> None:
        self.end = time.monotonic() + seconds
        self.message = message

    def check(self) -> None:
        proc.raise_if_cancelled()
        if time.monotonic() > self.end:
            raise TooliaError(self.message)


class WordIndex:
    """Kelimeler dikey merkezlerine göre sıralı: bir satırın kelimeleri ikili aramayla alınır
    (her hücrede sayfanın bütün kelimelerini taramak hücre × kelime idi)."""

    def __init__(self, words: list) -> None:
        self.words = sorted(words, key=lambda w: (w[1] + w[3]) / 2)
        self.keys = [(w[1] + w[3]) / 2 for w in self.words]

    def band(self, y0: float, y1: float) -> list:
        lo = bisect.bisect_left(self.keys, y0)
        hi = bisect.bisect_right(self.keys, y1)
        return self.words[lo:hi]


# En az 2 × 2 hücreli çizgili tablo tek çizimle oluşamaz. Daha azında `find_tables` çağrılmaz:
# çizgi olmasa da her harf için nesne kurar (metin sayfasında sürenin %96'sı oydu).
MIN_TABLE_LINES = 2


def line_count(page: pymupdf.Page, limit: int) -> int | None:
    """Sayfadaki çizim öğelerinin sayısı; None: ızgara `find_tables`'ın kaldıramayacağı kadar
    büyük (hücre sayısı yatay × dikey çizgi konumlarından tahmin edilir)."""
    xs: set[int] = set()
    ys: set[int] = set()
    items = 0
    for path in page.get_cdrawings():
        for item in path.get("items", ()):
            items += 1
            if item[0] == "l":
                (ax, ay), (bx, by) = item[1][:2], item[2][:2]
                if abs(ax - bx) < 1:
                    xs.add(round(ax))
                elif abs(ay - by) < 1:
                    ys.add(round(ay))
            elif item[0] == "re":
                r = item[1]
                xs.update((round(r[0]), round(r[2])))
                ys.update((round(r[1]), round(r[3])))
        if items > limit or max(0, len(xs) - 1) * max(0, len(ys) - 1) > limit:
            return None
    return items
