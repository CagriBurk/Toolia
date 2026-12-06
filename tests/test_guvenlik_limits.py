"""K12 kanıt testleri: metin boyut sınırı, cihaz kotası (M-01), yapısal error_code ve günlük
enjeksiyonu sertleştirmesi."""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from toolia import access, engines, lan
from toolia.api import app as app_module
from toolia.convert import html as html_conv
from toolia.convert.markdown import render as md_render
from toolia.errors import (
    MAX_TEXT_BYTES,
    BrokenPdfError,
    DiskFullError,
    EncryptedPdfError,
    ImageTooLargeError,
    PageRangeError,
    QuotaExceededError,
    TooliaError,
    UnsupportedFileError,
)
from toolia.jobs import workers
from toolia.settings import Settings
from toolia.storage import (
    DEVICE_MAX_BYTES,
    DEVICE_MAX_FILES,
    FileInUseError,
    FileNotInStoreError,
    FileStore,
    UploadTooLargeError,
)

PHONE = ("192.168.1.50", 5000)
PHONE2 = ("192.168.1.51", 5000)


# --- 1. Metin giriş boyut sınırı (MAX_TEXT_BYTES = 20 MB) -------------------------------------


def test_max_text_bytes_constant_is_20mb():
    assert MAX_TEXT_BYTES == 20 * 1024 * 1024


def test_read_markdown_rejects_oversized_file_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Büyük dosya belleğe okunmadan reddedilir (K5)."""
    p = tmp_path / "dev.md"
    p.write_bytes(b"a" * 2048)
    monkeypatch.setattr(md_render, "MAX_TEXT_BYTES", 1024)

    read_called = False
    orig_read_bytes = Path.read_bytes

    def spy_read_bytes(self: Path) -> bytes:
        nonlocal read_called
        if self == p:
            read_called = True
        return orig_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", spy_read_bytes)
    with pytest.raises(TooliaError, match="çok büyük") as exc:
        md_render.read_markdown(p, [])
    assert exc.value.code == "INPUT_TOO_LARGE"
    assert not read_called


def test_print_text_rejects_oversized_file_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    p = tmp_path / "dev.txt"
    p.write_bytes(b"b" * 2048)
    monkeypatch.setattr(html_conv, "MAX_TEXT_BYTES", 1024)

    read_called = False
    orig_read_bytes = Path.read_bytes

    def spy_read_bytes(self: Path) -> bytes:
        nonlocal read_called
        if self == p:
            read_called = True
        return orig_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", spy_read_bytes)
    with pytest.raises(TooliaError, match="çok büyük") as exc:
        html_conv.print_text(p, tmp_path / "out.pdf", browser_path=None)
    assert exc.value.code == "INPUT_TOO_LARGE"
    assert not read_called


def test_md_to_pdf_worker_rejects_oversized_file_and_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    store = FileStore(tmp_path / "files")
    meta = store.add_stream(io.BytesIO(b"x" * 2048), "not.md")
    monkeypatch.setattr(workers, "MAX_TEXT_BYTES", 1024)

    # Depodaki büyük dosya: read_bytes çağrılmadan durur.
    req_file = SimpleNamespace(
        file=meta.id,
        text=None,
        name="not.md",
        attachments=[],
        options=SimpleNamespace(model_dump=lambda: {}),
    )
    w1 = tmp_path / "w1"
    w1.mkdir()
    with pytest.raises(TooliaError, match="çok büyük") as exc1:
        workers.md_to_pdf(store, Settings(), req_file, lambda *_: None, w1, "j1")
    assert exc1.value.code == "INPUT_TOO_LARGE"

    # Satır içi büyük metin de reddedilir.
    req_inline = SimpleNamespace(
        file=None,
        text="ç" * 600,  # UTF-8'de 1200 bayt > 1024
        name="not.md",
        attachments=[],
        options=SimpleNamespace(model_dump=lambda: {}),
    )
    w2 = tmp_path / "w2"
    w2.mkdir()
    with pytest.raises(TooliaError, match="çok büyük") as exc2:
        workers.md_to_pdf(store, Settings(), req_inline, lambda *_: None, w2, "j2")
    assert exc2.value.code == "INPUT_TOO_LARGE"


# --- 2. Eşleşmiş cihaz başına dosya ve bayt kotası (M-01) -------------------------------------


def test_device_quota_defaults():
    assert DEVICE_MAX_FILES == 200
    assert DEVICE_MAX_BYTES == 2 * 1024 * 1024 * 1024


def test_device_file_count_quota_enforced_and_local_unrestricted(tmp_path: Path):
    store = FileStore(tmp_path / "files", device_max_files=2, device_max_bytes=10 * 1024 * 1024)

    # Yerel kullanıcı kotaya takılmaz.
    with access.acting_as(None):
        for i in range(4):
            store.add_stream(io.BytesIO(b"yerel"), f"pc-{i}.txt")

    # Eşleşmiş cihaz 2 dosya sınırına takılır.
    with access.acting_as("dev-a"):
        store.add_stream(io.BytesIO(b"1"), "a1.txt")
        store.add_stream(io.BytesIO(b"2"), "a2.txt")
        with pytest.raises(QuotaExceededError) as exc:
            store.add_stream(io.BytesIO(b"3"), "a3.txt")
        assert exc.value.code == "QUOTA_EXCEEDED"
        # Başarısız add_file da reddedilir.
        src = tmp_path / "extra.txt"
        src.write_bytes(b"extra")
        with pytest.raises(QuotaExceededError):
            store.add_file(src, "extra.txt")

    # Başka cihaz kendi kotasına sahiptir.
    with access.acting_as("dev-b"):
        store.add_stream(io.BytesIO(b"1"), "b1.txt")
        assert len(store.list()) == 1


def test_device_byte_quota_enforced_in_stream_add_file_and_new_version(tmp_path: Path):
    store = FileStore(tmp_path / "files", device_max_files=50, device_max_bytes=1024)

    with access.acting_as("dev-bytes"):
        m1 = store.add_stream(io.BytesIO(b"x" * 600), "a.bin")
        # Akışla kota aşımı: yarım klasör temizlenir.
        dirs_before = set(store.root.iterdir())
        with pytest.raises(QuotaExceededError) as exc:
            store.add_stream(io.BytesIO(b"y" * 600), "b.bin")
        assert exc.value.code == "QUOTA_EXCEEDED"
        assert set(store.root.iterdir()) == dirs_before

        # new_version da toplam bayt kotasını aşamaz.
        v2 = tmp_path / "v2.bin"
        v2.write_bytes(b"z" * 500)
        with pytest.raises(QuotaExceededError):
            store.new_version(m1.id, v2, "v2")

        # Eski dosya silinince kota açılır.
        store.delete(m1.id)
        store.add_stream(io.BytesIO(b"y" * 600), "b.bin")


def test_device_quota_http_413_and_error_code(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(lan, "lan_ips", lambda: ["192.168.1.10"])
    monkeypatch.setattr(engines, "detect_all", lambda _s: [])
    settings.lan = True
    app = app_module.create_app(settings, start_background=False)
    app.state.store._device_max_files = 1

    phone = TestClient(app, client=PHONE, follow_redirects=False)
    assert phone.get(f"/?t={app.state.sessions.pair_token}").status_code == 303

    r1 = phone.post("/api/files", files=[("files", ("ilk.txt", b"merhaba"))])
    assert r1.status_code == 200

    r2 = phone.post("/api/files", files=[("files", ("ikinci.txt", b"dunya"))])
    assert r2.status_code == 413
    body = r2.json()
    assert body["error_code"] == "QUOTA_EXCEEDED"
    assert "detail" in body


# --- 3. Yapısal error_code (backend hataları ve Job) ------------------------------------------


def test_error_subclasses_carry_standard_codes(tmp_path: Path):
    p = tmp_path / "x.pdf"
    assert BrokenPdfError(p).code == "BROKEN_PDF"
    assert EncryptedPdfError(p).code == "ENCRYPTED_PDF"
    assert DiskFullError().code == "DISK_FULL"
    assert FileInUseError().code == "FILE_IN_USE"
    assert PageRangeError("aralık").code == "PAGE_RANGE"
    assert UnsupportedFileError(p, "PDF").code == "UNSUPPORTED_FILE"
    assert ImageTooLargeError(p).code == "IMAGE_TOO_LARGE"
    assert QuotaExceededError("kota").code == "QUOTA_EXCEEDED"
    assert FileNotInStoreError("abc").code == "FILE_NOT_FOUND"
    assert UploadTooLargeError(10).code == "UPLOAD_TOO_LARGE"
    assert md_render.BrowserNotFoundError().code == "BROWSER_NOT_FOUND"
    assert TooliaError("düz").code is None
    assert TooliaError("özel", code="CUSTOM").code == "CUSTOM"


def test_with_display_name_preserves_error_code(tmp_path: Path):
    store = FileStore(tmp_path / "files")
    meta = store.add_stream(io.BytesIO(b"not a pdf"), "bozuk.pdf")
    err = BrokenPdfError(store.path(meta.id))
    wrapped = workers.with_display_name(err, store)
    assert wrapped.code == "BROKEN_PDF"
    assert "bozuk.pdf" in str(wrapped)


def test_job_exposes_structured_error_code_for_broken_pdf(settings: Settings):
    app = app_module.create_app(settings, start_background=False)
    client = TestClient(app)
    assert client.get("/api/session").status_code == 200

    up = client.post("/api/files", files=[("files", ("bozuk.pdf", b"not-a-valid-pdf"))])
    assert up.status_code == 200
    fid = up.json()[0]["id"]

    r = client.post("/api/jobs", json={"type": "compress", "files": [fid], "level": "kayipsiz"})
    assert r.status_code == 200
    job_id = r.json()["id"]

    job = app.state.jobs.wait(job_id, timeout=10)
    assert job.status == "hata"
    assert job.error_code == "BROKEN_PDF"

    api_job = client.get(f"/api/jobs/{job_id}").json()
    assert api_job["error_code"] == "BROKEN_PDF"


def test_app_error_handler_returns_error_code(settings: Settings):
    app = app_module.create_app(settings, start_background=False)
    client = TestClient(app)
    assert client.get("/api/session").status_code == 200

    r = client.get("/api/files/00000000000000000000000000000000")
    assert r.status_code == 404
    assert r.json()["error_code"] == "FILE_NOT_FOUND"


# --- 4. Günlük enjeksiyonu sertleştirmesi -----------------------------------------------------


def test_log_safe_strips_newlines():
    assert app_module._log_safe("GET /api/x\r\nFAKE LOG") == "GET /api/x  FAKE LOG"
    assert app_module._log_safe("192.168.1.5\nINFO injected") == "192.168.1.5 INFO injected"
