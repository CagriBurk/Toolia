"""Kitapçık (Booklet) dizilimi testleri: 4/5/6/8 sayfa eşleşmesi, sağdan ciltleme, API ve CLI."""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pymupdf
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from typer.testing import CliRunner

from tests.fixtures import make_fixtures as fx
from toolia import engines, proc
from toolia.api import app as app_module
from toolia.cli import app as cli_app
from toolia.core import layout
from toolia.core.paper import size_pt
from toolia.errors import TooliaError
from toolia.jobs.models import LayoutRequest
from toolia.settings import Settings


@pytest.fixture
def client(settings: Settings, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    with TestClient(app_module.create_app(settings, start_background=False)) as c:
        assert c.get("/api/session").status_code == 200
        yield c


def _upload(client: TestClient, path: Path, name: str | None = None) -> dict:
    r = client.post("/api/files", files=[("files", (name or path.name, path.read_bytes()))])
    assert r.status_code == 200, r.text
    return r.json()[0]


def _run_job(client: TestClient, payload: dict) -> dict:
    r = client.post("/api/jobs", json=payload)
    assert r.status_code == 200, r.text
    client.app.state.jobs.wait(r.json()["id"], timeout=120)
    return client.get(f"/api/jobs/{r.json()['id']}").json()


def _face_halves(path: Path) -> list[tuple[str, str]]:
    """Her çıktı yüzündeki sol ve sağ yarının metinlerini (Sayfa N ya da boş) döndürür."""
    pairs: list[tuple[str, str]] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            mid = page.rect.width / 2
            left_parts: list[str] = []
            right_parts: list[str] = []
            for block in page.get_text("blocks"):
                text = str(block[4]).strip()
                if not text:
                    continue
                cx = (block[0] + block[2]) / 2
                if cx < mid:
                    left_parts.append(text)
                else:
                    right_parts.append(text)
            pairs.append((" ".join(left_parts), " ".join(right_parts)))
    return pairs


def _extract_page_num(text: str) -> int | None:
    if not text:
        return None
    for tok in text.split():
        if tok.isdigit():
            return int(tok)
    raise AssertionError(f"Sayfa numarası bulunamadı: {text!r}")


def _face_page_numbers(path: Path) -> list[tuple[int | None, int | None]]:
    return [
        (_extract_page_num(left), _extract_page_num(right))
        for left, right in _face_halves(path)
    ]


@pytest.mark.parametrize(("page_count", "expected"), [
    (4, [(4, 1), (2, 3)]),
    (5, [(None, 1), (2, None), (None, 3), (4, 5)]),
    (6, [(None, 1), (2, None), (6, 3), (4, 5)]),
    (8, [(8, 1), (2, 7), (6, 3), (4, 5)]),
])
def test_booklet_left_binding_exact_page_mapping(
    tmp_path: Path, page_count: int, expected: list[tuple[int | None, int | None]]
):
    src = fx.numbered(tmp_path / f"src_{page_count}.pdf", page_count, with_toc=False)
    progress: list[float] = []
    out = layout.booklet_pdf(src, tmp_path / "booklet.pdf", on_progress=progress.append)

    assert _face_page_numbers(out) == expected
    assert progress[-1] == 1.0 and len(progress) == len(expected)

    a4_w, a4_h = size_pt("A4")
    with pymupdf.open(out) as doc:
        for page in doc:
            assert round(page.rect.width) == a4_h
            assert round(page.rect.height) == a4_w
            assert page.rect.width > page.rect.height


@pytest.mark.parametrize(("page_count", "expected"), [
    (4, [(1, 4), (3, 2)]),
    (6, [(1, None), (None, 2), (3, 6), (5, 4)]),
    (8, [(1, 8), (7, 2), (3, 6), (5, 4)]),
])
def test_booklet_right_binding_mirrors_left_and_right(
    tmp_path: Path, page_count: int, expected: list[tuple[int | None, int | None]]
):
    src = fx.numbered(tmp_path / f"rtl_{page_count}.pdf", page_count, with_toc=False)
    out = layout.booklet_pdf(src, tmp_path / "booklet_sag.pdf", binding="sag")
    assert _face_page_numbers(out) == expected


def test_booklet_spec_paper_border_and_in_place(tmp_path: Path):
    src = fx.numbered(tmp_path / "alti.pdf", 6, with_toc=False)
    out_border = layout.booklet_pdf(
        src, tmp_path / "b.pdf", spec="1-4", paper="A5", border=True
    )
    out_plain = layout.booklet_pdf(
        src, tmp_path / "p.pdf", spec="1-4", paper="A5", border=False
    )
    a5_w, a5_h = size_pt("A5")
    assert _face_page_numbers(out_border) == [(4, 1), (2, 3)]
    with pymupdf.open(out_border) as doc_b, pymupdf.open(out_plain) as doc_p:
        assert (round(doc_b[0].rect.width), round(doc_b[0].rect.height)) == (a5_h, a5_w)
        assert len(doc_b[0].get_drawings()) > len(doc_p[0].get_drawings())

    # Yerinde üzerine yazma
    layout.booklet_pdf(src, src, spec="1-4")
    assert _face_page_numbers(src) == [(4, 1), (2, 3)]


def test_booklet_validation_and_cancellation(tmp_path: Path):
    src = fx.numbered(tmp_path / "a.pdf", 4, with_toc=False)
    with pytest.raises(TooliaError, match="ciltleme"):
        layout.booklet_pdf(src, tmp_path / "x.pdf", binding="ust")
    with pytest.raises(TooliaError, match="negatif"):
        layout.booklet_pdf(src, tmp_path / "x.pdf", margin_mm=-1)
    with pytest.raises(TooliaError, match="çok büyük"):
        layout.booklet_pdf(src, tmp_path / "x.pdf", paper="A5", margin_mm=120)
    with proc.cancel_scope(lambda: True), pytest.raises(proc.Cancelled):
        layout.booklet_pdf(src, tmp_path / "x.pdf")


def test_booklet_request_model_validation():
    req = LayoutRequest(type="layout", file="a" * 32, mode="booklet", binding="sag", border=False)
    assert req.mode == "booklet" and req.binding == "sag" and req.border is False
    with pytest.raises(ValidationError):
        LayoutRequest(type="layout", file="a" * 32, mode="booklet", binding="yukari")


def test_booklet_api_integration_and_encryption(client: TestClient, tmp_path: Path):
    src = fx.numbered(tmp_path / "notlar.pdf", 5, with_toc=False, password="parola")
    meta = _upload(client, src)
    job = _run_job(client, {
        "type": "layout",
        "file": meta["id"],
        "mode": "booklet",
        "paper": "A4",
        "binding": "sol",
        "border": False,
        "passwords": {meta["id"]: "parola"},
    })
    assert job["status"] == "bitti", job
    out_meta = job["files"][0]
    assert out_meta["name"].endswith("_kitapcik.pdf")
    assert out_meta["encrypted"]

    out_path = client.app.state.store.path(out_meta["id"])
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(out_path)
    with pymupdf.open(out_path) as doc:
        assert doc.authenticate("parola")
        assert doc.page_count == 4


def test_booklet_cli_command(tmp_path: Path):
    src = fx.numbered(tmp_path / "cli_src.pdf", 4, with_toc=False)
    out = tmp_path / "cli_kitapcik.pdf"
    result = CliRunner().invoke(
        cli_app,
        ["kitapcik", str(src), "-o", str(out), "--ciltleme", "sag", "--cerceve"],
    )
    assert result.exit_code == 0, result.output
    assert out.is_file()
    assert _face_page_numbers(out) == [(1, 4), (3, 2)]
