import os
from pathlib import Path

import pytest

from toolia.settings import Settings, load_settings


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults_are_local_only():
    s = Settings()
    assert s.host == "127.0.0.1"
    assert s.port == 8790
    assert "0.0.0.0" not in s.allowed_hosts


def test_load_overrides_and_engines(tmp_path: Path):
    cfg = write(
        tmp_path / "config.toml",
        'port = 9000\nretention_hours = 6\ndata_dir = "D:\\\\veri"\n'
        '[engines]\ntesseract = "C:\\\\tess\\\\tesseract.exe"\n',
    )
    s = load_settings(cfg)
    assert s.port == 9000
    assert s.retention_hours == 6
    assert s.data_dir == Path("D:\\veri")
    assert s.engines.tesseract == "C:\\tess\\tesseract.exe"
    assert s.engines.libreoffice == ""
    assert s.config_file == cfg


def test_data_dir_expands_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PDFTEST_ROOT", str(tmp_path))
    # Ortam değişkeni işletim sisteminin sözdizimiyle: Windows %AD%, Linux $AD.
    ref = "%PDFTEST_ROOT%\\\\x" if os.name == "nt" else "$PDFTEST_ROOT/x"
    cfg = write(tmp_path / "c.toml", f'data_dir = "{ref}"\n')
    assert load_settings(cfg).data_dir == tmp_path / "x"


def test_unknown_key_is_an_error(tmp_path: Path):
    cfg = write(tmp_path / "c.toml", "prot = 9000\n")
    with pytest.raises(ValueError, match="prot"):
        load_settings(cfg)


def test_unknown_engine_key_is_an_error(tmp_path: Path):
    cfg = write(tmp_path / "c.toml", '[engines]\nword = "x"\n')
    with pytest.raises(ValueError, match="word"):
        load_settings(cfg)


def test_ensure_dirs(settings: Settings):
    settings.ensure_dirs()
    assert settings.files_dir.is_dir()
    assert settings.jobs_dir.is_dir()
    assert settings.logs_dir.is_dir()


def test_config_with_bom_is_read(tmp_path):
    """Not Defteri / PowerShell BOM'lu UTF-8 yazar; uygulama yine açılmalı (kurulum denemesinde
    BOM'lu config.toml uygulamayı açtırmadı)."""
    from toolia.settings import load_settings

    cfg = tmp_path / "config.toml"
    cfg.write_bytes("\ufeffport = 8800\nvault_path = 'C:/Kasa/Ödev'\n".encode())
    s = load_settings(cfg)
    assert s.port == 8800 and str(s.vault_path).endswith("Ödev")


# --- 0.12.0: veri klasörü PdfAtolye → Toolia ------------------------------------------------


def test_legacy_data_dir_is_used_until_moved_then_migrated(tmp_path, monkeypatch):
    from toolia import settings as s

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("TOOLIA_CONFIG", raising=False)
    old = tmp_path / "PdfAtolye"
    (old / "imzalar").mkdir(parents=True)
    (old / "imzalar" / "imza.png").write_bytes(b"x")
    assert s.default_data_dir() == old  # taşınmadan önce eski klasör: belgeler görünür
    assert s.migrate_on_startup(tmp_path / "config.toml") is False  # açık ayar: dokunma
    assert old.exists()
    assert s.migrate_on_startup(None) is True
    assert not old.exists()
    assert (tmp_path / "Toolia" / "imzalar" / "imza.png").read_bytes() == b"x"
    assert s.default_data_dir() == tmp_path / "Toolia"
    assert s.migrate_on_startup(None) is False  # ikinci kez: yapacak iş yok


def test_legacy_data_dir_kept_when_move_fails_or_new_exists(tmp_path, monkeypatch):
    from toolia import settings as s

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    old = tmp_path / "PdfAtolye"
    old.mkdir()

    def locked(self, target):
        raise PermissionError("kilitli")

    monkeypatch.setattr(Path, "rename", locked)
    assert s.migrate_legacy_data_dir() is False
    assert s.default_data_dir() == old  # eski sürüm açıkken: eski klasörle devam
    monkeypatch.undo()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    (tmp_path / "Toolia").mkdir()
    assert s.migrate_legacy_data_dir() is False  # iki klasör de varsa hiçbirine dokunma
    assert old.exists() and s.default_data_dir() == tmp_path / "Toolia"


# --- Faz 0.8: config.toml katı tür doğrulaması (K4, K12) ---------------------------------------


@pytest.mark.parametrize(
    "toml_text,expected_key",
    [
        ("port = true\n", "port"),
        ("port = false\n", "port"),
        ('port = "8790"\n', "port"),
        ("port = 0\n", "port"),
        ("port = 65536\n", "port"),
        ("port = 8790.5\n", "port"),
        ("max_upload_mb = true\n", "max_upload_mb"),
        ("max_upload_mb = 0\n", "max_upload_mb"),
        ("max_upload_mb = -5\n", "max_upload_mb"),
        ("max_upload_mb = 1.5\n", "max_upload_mb"),
        ('max_upload_mb = "100"\n', "max_upload_mb"),
        ("max_request_mb = false\n", "max_request_mb"),
        ("max_request_mb = 0\n", "max_request_mb"),
        ("retention_hours = true\n", "retention_hours"),
        ("retention_hours = 0\n", "retention_hours"),
        ("retention_hours = -1.5\n", "retention_hours"),
        ("retention_hours = nan\n", "retention_hours"),
        ("retention_hours = inf\n", "retention_hours"),
        ('retention_hours = "24"\n', "retention_hours"),
        ('lan = "true"\n', "lan"),
        ("lan = 1\n", "lan"),
        ('welcome_done = "yes"\n', "welcome_done"),
        ("open_browser = 0\n", "open_browser"),
        ("host = 127\n", "host"),
        ("default_theme = 42\n", "default_theme"),
        ("default_paper = false\n", "default_paper"),
        ("data_dir = 123\n", "data_dir"),
        ("vault_path = true\n", "vault_path"),
        ('allowed_hosts = "127.0.0.1"\n', "allowed_hosts"),
        ("allowed_hosts = [123]\n", "allowed_hosts"),
        ('engines = "libreoffice"\n', "engines"),
        ("[engines]\ntesseract = 123\n", "tesseract"),
        ("[engines]\nlibreoffice = true\n", "libreoffice"),
    ],
)
def test_load_settings_rejects_wrong_types(tmp_path: Path, toml_text: str, expected_key: str):
    cfg = write(tmp_path / "bad.toml", toml_text)
    with pytest.raises(ValueError, match=expected_key):
        load_settings(cfg)


def test_load_settings_accepts_float_retention_and_valid_booleans(tmp_path: Path):
    cfg = write(
        tmp_path / "ok.toml",
        'host = "127.0.0.1"\n'
        "port = 8080\n"
        "retention_hours = 0.5\n"
        "max_upload_mb = 100\n"
        "max_request_mb = 200\n"
        "lan = true\n"
        "welcome_done = true\n"
        "open_browser = false\n"
        'default_theme = "ders"\n'
        'default_paper = "A4"\n'
        'allowed_hosts = ["127.0.0.1", "localhost"]\n'
        '[engines]\nlatex = "C:/miktex/pdflatex.exe"\n',
    )
    s = load_settings(cfg)
    assert s.port == 8080
    assert s.retention_hours == 0.5
    assert s.max_upload_mb == 100
    assert s.max_request_mb == 200
    assert s.lan is True
    assert s.welcome_done is True
    assert s.open_browser is False
    assert s.allowed_hosts == ["127.0.0.1", "localhost"]
    assert s.engines.latex == "C:/miktex/pdflatex.exe"
