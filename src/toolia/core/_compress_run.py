"""PyMuPDF sıkıştırmasını ayrı süreçte çalıştırır. `core/compress.py` çağırır.

İstek stdin'den tek JSON olarak gelir: şifre komut satırında ya da ortamda görünmez. İlerleme ve
hata stdout'a `PA_SIK {json}` satırlarıyla yazılır.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PREFIX = "PA_SIK "


def emit(**data) -> None:
    print(PREFIX + json.dumps(data), flush=True)  # ASCII: konsol kodlamasından bağımsız


def main() -> int:
    # PyMuPDF 2 açılışta kullanmadığımız sayfa düzeni modelini (onnx, numpy) yükler; her işte
    # ~1 sn sürerdi. Masaüstü paketinde bu modül zaten yok (`paket/derle.py`, PRUNE).
    sys.modules.setdefault("pymupdf.layout", None)  # type: ignore[arg-type]
    from toolia.core import compress
    from toolia.errors import is_disk_full

    args = json.loads(sys.stdin.buffer.read())
    try:
        compress.shrink(Path(args["input"]), Path(args["output"]), args["level"],
                        args["password"], lambda f, m: emit(progress=f, message=m))
    except Exception as e:
        emit(error=f"{type(e).__name__}: {e}", disk_full=is_disk_full(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
