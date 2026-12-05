"""Dalga 3: İş Akışı Reçeteleri (recipes.py, routes_recipes.py, pipeline işçisi)."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pikepdf
import pymupdf
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError

from tests.fixtures import make_fixtures as fx
from toolia import engines, lan
from toolia.api import app as app_module
from toolia.api import routes_recipes
from toolia.core import compress as compresslib
from toolia.core import security
from toolia.errors import TooliaError
from toolia.jobs import JobManager, JobRequest, models, workers
from toolia.recipes import BUILTIN_IDS, MAX_CUSTOM_RECIPES, RecipeCreate, RecipeStore
from toolia.settings import Settings
from toolia.storage import FileStore

_JOB_ADAPTER = TypeAdapter(JobRequest)


def _fake_request(app, host: str = "127.0.0.1"):
    return SimpleNamespace(app=app, client=SimpleNamespace(host=host, port=5000))


def _pdf_with_metadata(path: Path, pages: int = 3) -> Path:
    doc = pymupdf.open()
    for i in range(pages):
        doc.new_page().insert_text((72, 72), f"İçerik sayfası {i + 1}")
    doc.set_metadata({
        "title": "Gizli Taslak",
        "author": "Test Yazarı",
        "subject": "Ders Notu",
    })
    doc.save(path)
    doc.close()
    return path


@pytest.fixture
def manager(settings: Settings):
    store = FileStore(settings.files_dir)
    mgr = JobManager(store, settings)
    try:
        yield mgr
    finally:
        mgr.shutdown()


# --- yerleşik ve özel reçeteler (depo + rota işleyicileri) --------------------------------------


def test_builtin_recipes_listed_and_protected(settings: Settings, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    app = app_module.create_app(settings, start_background=False)

    # Rotalar uygulamaya kayıtlı olmalı (GET/POST /api/recipes, DELETE /api/recipes/{recipe_id}).
    paths = app.openapi()["paths"]
    assert {"get", "post"} <= set(paths["/api/recipes"])
    assert "delete" in paths["/api/recipes/{recipe_id}"]

    req = _fake_request(app, "127.0.0.1")
    data = routes_recipes.list_recipes(req)
    assert data["local"] is True
    ids = [item["id"] for item in data["recipes"]]
    assert ids == [
        "taranmis-ders-notu",
        "paylasima-hazirla",
        "arsiv-belgesi",
        "sunum-slayt-paketi",
    ]
    assert all(item["builtin"] is True for item in data["recipes"])

    for builtin_id in BUILTIN_IDS:
        with pytest.raises(TooliaError, match="Yerleşik"):
            routes_recipes.delete_recipe(req, builtin_id)


def test_custom_recipe_crud_and_atomic_persistence(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    app = app_module.create_app(settings, start_background=False)
    req = _fake_request(app, "127.0.0.1")

    body = RecipeCreate.model_validate({
        "name": "  Haftalık   rapor  ",
        "description": "Numara ekle ve sıkıştır",
        "steps": [
            {
                "type": "page_numbers",
                "position": "bottom-right",
                "start": 1,
                "skip_first": True,
            },
            {"type": "clean_metadata"},
            {"type": "compress", "level": "dengeli"},
        ],
    })
    rec = routes_recipes.create_recipe(req, body)
    assert rec["builtin"] is False
    assert rec["name"] == "Haftalık rapor"
    assert len(rec["steps"]) == 3

    recipes_file = settings.data_dir / "recipes.json"
    assert recipes_file.is_file()
    assert not list(settings.data_dir.glob(".recipes.*.tmp"))
    raw = json.loads(recipes_file.read_text(encoding="utf-8"))
    assert len(raw["recipes"]) == 1 and raw["recipes"][0]["id"] == rec["id"]

    listed = routes_recipes.list_recipes(req)["recipes"]
    assert any(item["id"] == rec["id"] for item in listed)

    assert routes_recipes.delete_recipe(req, rec["id"]) == {"ok": True}
    with pytest.raises(HTTPException) as exc:
        routes_recipes.delete_recipe(req, rec["id"])
    assert exc.value.status_code == 404

    listed_after = routes_recipes.list_recipes(req)["recipes"]
    assert all(item["id"] != rec["id"] for item in listed_after)


def test_recipe_validation_and_no_password_storage(settings: Settings):
    bad_payloads = [
        {"name": "   ", "steps": [{"type": "clean_metadata"}]},
        {"name": "Boş", "steps": []},
        {"name": "Çok uzun", "steps": [{"type": "clean_metadata"}] * 9},
        {"name": "Bilinmeyen", "steps": [{"type": "encrypt"}]},
        {"name": "Boş filigran", "steps": [{"type": "watermark", "text": "   "}]},
        {
            "name": "Şifreli reçete",
            "password": "gizli",
            "steps": [{"type": "clean_metadata"}],
        },
        {
            "name": "Adımda şifre",
            "steps": [{"type": "clean_metadata", "password": "gizli"}],
        },
    ]
    for payload in bad_payloads:
        with pytest.raises(ValidationError):
            RecipeCreate.model_validate(payload)

    store = RecipeStore(settings.data_dir)
    with pytest.raises(TooliaError, match="Şifre"):
        store.save("Gizli", [{"type": "clean_metadata", "password": "secret"}])
    assert not (settings.data_dir / "recipes.json").exists()


def test_custom_recipe_limit_and_corrupt_file_recovery(tmp_path: Path):
    store = RecipeStore(tmp_path)
    for i in range(MAX_CUSTOM_RECIPES):
        store.save(f"Reçete {i + 1}", [{"type": "clean_metadata"}])
    assert len(store.list_custom()) == MAX_CUSTOM_RECIPES

    with pytest.raises(TooliaError, match="En fazla 50"):
        store.save("51. reçete", [{"type": "clean_metadata"}])

    # Bozuk recipes.json yerleşik reçeteleri bozmaz.
    (tmp_path / "recipes.json").write_text("{bozuk-json", encoding="utf-8")
    all_recipes = store.list_all()
    assert len(all_recipes) == 4
    assert all(r.builtin for r in all_recipes)

    # Bozuk dosyanın üzerine yazmadan önce yedeği alınır (K4: içerik sessizce kaybolmaz).
    store.save("Yeni", [{"type": "clean_metadata"}])
    backups = list(tmp_path.glob("recipes.json.bozuk-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{bozuk-json"
    assert [r.name for r in store.list_custom()] == ["Yeni"]


def test_unreadable_recipe_file_blocks_write_instead_of_erasing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Dosya geçici olarak okunamazsa (virüs tarayıcı, OneDrive kilidi) kaydetme reddedilir;
    eskiden boş liste sanılıp bütün özel reçetelerin üzerine yazılıyordu."""
    store = RecipeStore(tmp_path)
    for i in range(3):
        store.save(f"Reçete {i}", [{"type": "clean_metadata"}])
    before = (tmp_path / "recipes.json").read_bytes()

    real_read = Path.read_text

    def locked(self, *a, **kw):
        if self.name == "recipes.json":
            raise PermissionError(13, "kilitli")
        return real_read(self, *a, **kw)

    monkeypatch.setattr(Path, "read_text", locked)
    assert [r.builtin for r in store.list_all()] == [True] * 4  # listeleme düşmez
    with pytest.raises(TooliaError, match="okunamıyor"):
        store.save("Dördüncü", [{"type": "clean_metadata"}])
    with pytest.raises(TooliaError, match="okunamıyor"):
        store.delete("ozel-000000000000")
    monkeypatch.undo()
    assert (tmp_path / "recipes.json").read_bytes() == before


def test_invalid_entry_is_backed_up_before_rewrite(tmp_path: Path):
    store = RecipeStore(tmp_path)
    store.save("Sağlam", [{"type": "clean_metadata"}])
    data = json.loads((tmp_path / "recipes.json").read_text(encoding="utf-8"))
    data["recipes"].append({"id": "ozel-eski", "name": "Eski", "steps": [{"type": "yok"}]})
    (tmp_path / "recipes.json").write_text(json.dumps(data), encoding="utf-8")

    store.save("Yeni", [{"type": "clean_metadata"}])
    backups = list(tmp_path.glob("recipes.json.bozuk-*"))
    assert len(backups) == 1 and "ozel-eski" in backups[0].read_text(encoding="utf-8")
    assert [r.name for r in store.list_custom()] == ["Sağlam", "Yeni"]


def test_lan_phone_can_read_but_cannot_write_or_delete_recipes(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    app = app_module.create_app(settings, start_background=False)
    local_req = _fake_request(app, "127.0.0.1")
    phone_req = _fake_request(app, "192.168.1.50")

    body = RecipeCreate.model_validate({
        "name": "Yerel reçete",
        "steps": [{"type": "clean_metadata"}],
    })
    created = routes_recipes.create_recipe(local_req, body)
    custom_id = created["id"]

    # Telefon yalnız yerleşik reçeteleri okur (bilgisayarın özel reçeteleri ona görünmez),
    # yazamaz / silemez.
    phone_list = routes_recipes.list_recipes(phone_req)
    assert phone_list["local"] is False
    assert phone_list["recipes"] and all(r["builtin"] for r in phone_list["recipes"])
    assert not any(r["id"] == custom_id for r in phone_list["recipes"])

    with pytest.raises(TooliaError, match="bilgisayardan"):
        routes_recipes.create_recipe(phone_req, body)

    with pytest.raises(TooliaError, match="bilgisayardan"):
        routes_recipes.delete_recipe(phone_req, custom_id)

    assert any(r["id"] == custom_id for r in routes_recipes.list_recipes(local_req)["recipes"])


# --- pipeline işçisi: gerçek PDF zinciri, sızıntı yok, şifre, iptal ----------------------------


def test_pipeline_three_steps_no_intermediate_leak(manager: JobManager, tmp_path: Path):
    src = _pdf_with_metadata(tmp_path / "ders.pdf", pages=3)
    meta = manager.store.add_file(src, "ders.pdf", source="upload")
    assert len(manager.store.list()) == 1

    req = _JOB_ADAPTER.validate_python({
        "type": "pipeline",
        "file": meta.id,
        "recipe_name": "Arşiv belgesi",
        "steps": [
            {
                "type": "page_numbers",
                "position": "bottom-center",
                "start": 1,
                "skip_first": False,
            },
            {"type": "clean_metadata"},
            {"type": "compress", "level": "dengeli"},
        ],
    })
    job = manager.wait(manager.submit(req).id, timeout=120)
    assert job.status == "bitti", job.error
    assert len(job.outputs) == 1
    assert len(job.warnings) >= 2

    # Ara dosyalar depoya EKLENMEZ: depoda yalnız girdi + 1 nihai çıktı olmalı.
    stored = manager.store.list()
    assert len(stored) == 2
    out_id = job.outputs[0]
    assert {m.id for m in stored} == {meta.id, out_id}

    out_path = manager.store.path(out_id)
    with pymupdf.open(out_path) as doc:
        assert doc.page_count == 3
        assert "1" in doc[0].get_text()
        assert "3" in doc[2].get_text()
        assert not (doc.metadata or {}).get("author")


def test_pipeline_step_error_names_user_file_not_intermediate(
    manager: JobManager, tmp_path: Path, monkeypatch
):
    """Ara adımın hatası `step_01.pdf` gibi geçici adı değil, kullanıcının dosyasını anar."""
    from toolia.errors import BrokenPdfError

    def broken(src, out, password=None):
        raise BrokenPdfError(Path(src))

    monkeypatch.setattr(security, "repair", broken)
    meta = manager.store.add_file(_pdf_with_metadata(tmp_path / "ders.pdf"), "ders notu.pdf",
                                  source="upload")
    req = _JOB_ADAPTER.validate_python({
        "type": "pipeline", "file": meta.id,
        "steps": [{"type": "clean_metadata"}, {"type": "repair"}],
    })
    job = manager.wait(manager.submit(req).id, timeout=120)
    assert job.status == "hata"
    assert "step_" not in job.error, job.error
    assert "ders notu.pdf" in job.error and "Adım 2/2" in job.error, job.error


def test_pipeline_watermark_nup_and_booklet_repair(manager: JobManager, tmp_path: Path):
    src = fx.numbered(tmp_path / "slayt.pdf", 4, with_toc=False)
    meta = manager.store.add_file(src, "slayt.pdf", source="upload")

    req1 = _JOB_ADAPTER.validate_python({
        "type": "pipeline",
        "file": meta.id,
        "steps": [
            {"type": "watermark", "text": "TASLAK", "opacity": 0.25, "angle": 30},
            {"type": "nup", "per_sheet": 2, "notes_side": True, "paper": "A4"},
        ],
    })
    job1 = manager.wait(manager.submit(req1).id, timeout=120)
    assert job1.status == "bitti", job1.error
    with pymupdf.open(manager.store.path(job1.outputs[0])) as doc:
        assert doc.page_count == 2  # 4 slayt, yaprak başına 2 → 2 sayfa

    req2 = _JOB_ADAPTER.validate_python({
        "type": "pipeline",
        "file": meta.id,
        "steps": [
            {"type": "repair"},
            {"type": "booklet", "paper": "A4", "binding": "sol"},
        ],
    })
    job2 = manager.wait(manager.submit(req2).id, timeout=120)
    assert job2.status == "bitti", job2.error
    with pymupdf.open(manager.store.path(job2.outputs[0])) as doc:
        assert doc.page_count == 2  # 4 sayfalık kitapçık → 1 yaprak, 2 yüz


def test_pipeline_encrypted_pdf_keeps_encryption_and_excludes_password(
    manager: JobManager, tmp_path: Path
):
    plain = _pdf_with_metadata(tmp_path / "gizli_plain.pdf", pages=2)
    enc = tmp_path / "gizli.pdf"
    security.encrypt(plain, enc, "sifre1234")
    meta = manager.store.add_file(enc, "gizli.pdf", source="upload")

    req = _JOB_ADAPTER.validate_python({
        "type": "pipeline",
        "file": meta.id,
        "password": "sifre1234",
        "steps": [
            {"type": "clean_metadata"},
            {"type": "compress", "level": "kayipsiz"},
        ],
    })
    job = manager.wait(manager.submit(req).id, timeout=120)
    assert job.status == "bitti", job.error

    # Şifre ne iş kaydına ne view çıktısına sızar.
    record = (manager.dir / f"{job.id}.json").read_text(encoding="utf-8")
    assert "sifre1234" not in record
    assert "sifre1234" not in json.dumps(job.view())

    # Çıktı hâlâ şifrelidir ve aynı şifreyle açılır.
    out_path = manager.store.path(job.outputs[0])
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(out_path)
    with pikepdf.open(out_path, password="sifre1234") as pdf:
        assert len(pdf.pages) == 2


def test_pipeline_cancellation_stops_before_next_step_and_leaks_nothing(
    manager: JobManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    src = fx.numbered(tmp_path / "iptal.pdf", 2, with_toc=False)
    meta = manager.store.add_file(src, "iptal.pdf", source="upload")

    entered = threading.Event()
    release = threading.Event()
    step2_called: list[bool] = []
    real_clean = security.clean_metadata

    def slow_clean(in_path, out_path, password=None):
        entered.set()
        release.wait(10)
        return real_clean(in_path, out_path, password)

    def track_compress(*args, **kwargs):
        step2_called.append(True)
        return compresslib.CompressResult(args[1], 100, 100, True, "orijinal")

    monkeypatch.setattr(security, "clean_metadata", slow_clean)
    monkeypatch.setattr(compresslib, "compress", track_compress)

    req = _JOB_ADAPTER.validate_python({
        "type": "pipeline",
        "file": meta.id,
        "steps": [
            {"type": "clean_metadata"},
            {"type": "compress", "level": "dengeli"},
        ],
    })
    submitted = manager.submit(req)
    assert entered.wait(10), "1. adım başlamadı"

    manager.cancel(submitted.id)
    release.set()
    job = manager.wait(submitted.id, timeout=15)
    assert job.status == "iptal"
    assert job.outputs == []
    assert not step2_called
    assert len(manager.store.list()) == 1  # ara dosya sızmadı


def test_pipeline_progress_reports_step_fractions(manager: JobManager, tmp_path: Path):
    src = fx.numbered(tmp_path / "ilerleme.pdf", 2, with_toc=False)
    meta = manager.store.add_file(src, "ilerleme.pdf", source="upload")
    seen: list[tuple[float, str]] = []

    req = models.PipelineRequest(
        type="pipeline",
        file=meta.id,
        steps=[
            {"type": "clean_metadata"},
            {"type": "compress", "level": "kayipsiz"},
        ],
    )
    work = tmp_path / "work"
    work.mkdir()

    res = workers.pipeline(
        manager.store,
        manager.settings,
        req,
        lambda frac, msg: seen.append((frac, msg)),
        work,
        "job123",
    )
    assert len(res.outputs) == 1
    assert any("Adım 1/2" in m for _, m in seen)
    assert any("Adım 2/2" in m for _, m in seen)
    fracs = [f for f, _ in seen]
    assert fracs == sorted(fracs)
    assert fracs[0] >= 0.0 and fracs[-1] == 1.0


# --- HTTP / TestClient uçtan uca doğrulama ------------------------------------------------------


def test_api_recipes_and_pipeline_http(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(lan, "lan_ips", lambda: ["192.168.1.10"])
    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    settings.lan = True
    app = app_module.create_app(settings, start_background=False)

    with (
        TestClient(app, client=("127.0.0.1", 5000)) as local,
        TestClient(app, client=("192.168.1.50", 5000), follow_redirects=False) as phone,
    ):
        assert local.get("/api/session").status_code == 200
        assert len(local.get("/api/recipes").json()["recipes"]) == 4

        created = local.post(
            "/api/recipes",
            json={"name": "HTTP Reçete", "steps": [{"type": "clean_metadata"}]},
        )
        assert created.status_code == 200
        rid = created.json()["id"]

        assert local.delete("/api/recipes/paylasima-hazirla").status_code == 400

        pair = app.state.sessions.pair_token
        assert phone.get(f"/?t={pair}").status_code == 303
        assert phone.get("/api/recipes").status_code == 200
        assert phone.post(
            "/api/recipes",
            json={"name": "Telefon", "steps": [{"type": "clean_metadata"}]},
        ).status_code == 400
        assert phone.delete(f"/api/recipes/{rid}").status_code == 400

        src = _pdf_with_metadata(tmp_path / "http.pdf", pages=2)
        up = local.post("/api/files", files=[("files", ("http.pdf", src.read_bytes()))])
        assert up.status_code == 200
        fid = up.json()[0]["id"]

        submitted = local.post(
            "/api/jobs",
            json={
                "type": "pipeline",
                "file": fid,
                "steps": [
                    {"type": "page_numbers"},
                    {"type": "clean_metadata"},
                    {"type": "compress", "level": "dengeli"},
                ],
            },
        )
        assert submitted.status_code == 200
        job_id = submitted.json()["id"]
        app.state.jobs.wait(job_id, timeout=120)
        job = local.get(f"/api/jobs/{job_id}").json()
        assert job["status"] == "bitti" and len(job["outputs"]) == 1
        assert len(app.state.store.list()) == 2
