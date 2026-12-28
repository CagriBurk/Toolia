"""GUVENLIK_KURALLARI.md'deki kuralların otomatik denetimi (kod taraması, uygulama çalıştırılmaz).

Bu testlerden biri kırmızıya dönerse kuralı gevşetmek yerine kodu kurala uydur. Yeni bir istisna
gerçekten gerekiyorsa aşağıdaki listeye GEREKÇESİYLE eklenir; liste bilinçli kararların kaydıdır.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = sorted([*(ROOT / "src" / "toolia").rglob("*.py"), *(ROOT / "paket").rglob("*.py")])


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _trees():
    for path in SOURCES:
        yield _rel(path), ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _base_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


# --- K3: alt süreç ------------------------------------------------------------------------------

# Alt süreç açabilen modüller. Yeni modül eklemeden önce `proc` (süre sınırı, iptal, süreç ağacı)
# yetmiyor mu diye bak.
SUBPROCESS_MODULES = {
    "src/toolia/proc.py": "alt süreçlerin ortak kapısı: süre sınırı, iptal, süreç ağacı",
    "src/toolia/engines.py": "motor sürümünü okumak (`--version`)",
    "src/toolia/convert/office.py": "Linux'ta kurulu yazı tiplerini listelemek (fc-list)",
    "src/toolia/desktop.py": "uygulama penceresi (tarayıcı) ve Linux bildirimleri",
    "src/toolia/kurulum.py": "kurulum: kısayollar, kaldırma, Linux paket yöneticisi",
    "src/toolia/native.py": "klasör seçme penceresi, dosyayı Gezgin'de gösterme",
    "paket/derle.py": "paket derleme (geliştiricinin bilgisayarı, imza denetimi)",
}
_SUBPROCESS_CALLS = {"run", "Popen", "call", "check_call", "check_output", "getoutput",
                     "getstatusoutput"}
_OS_EXEC = {"system", "popen", "startfile", "execv", "execve", "execvp", "execl", "execlp",
            "spawnv", "spawnl", "spawnve", "posix_spawn", "posix_spawnp"}


def test_k3_only_listed_modules_start_processes():
    found: dict[str, set[str]] = {}
    for rel, tree in _trees():
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            base, attr = _base_name(node.func.value), node.func.attr
            if (base == "subprocess" and attr in _SUBPROCESS_CALLS) or (
                    base == "os" and attr in _OS_EXEC):
                found.setdefault(rel, set()).add(f"{base}.{attr}")
    unknown = {m: sorted(c) for m, c in found.items() if m not in SUBPROCESS_MODULES}
    assert not unknown, (
        f"Bu modüller alt süreç açıyor ama izin listesinde yok: {unknown}. Alt süreci "
        "`toolia.proc` üzerinden aç (GUVENLIK_KURALLARI.md, K3); gerçekten gerekiyorsa "
        "SUBPROCESS_MODULES'a gerekçesiyle ekle.")
    stale = sorted(set(SUBPROCESS_MODULES) - set(found))
    assert not stale, f"Artık alt süreç açmayan modüller listeden çıkarılmalı: {stale}"


# --- K2: yorumlayıcıya veri gömme ---------------------------------------------------------------

_SHELLS = re.compile(r"(?:^|[\\/])(powershell|pwsh|cmd|bash|sh|zsh)(\.exe)?$", re.IGNORECASE)
_SHELL_CONSTANTS = {"POWERSHELL", "CMD"}  # engines.windows_program(engines.POWERSHELL)


def _is_shell(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return bool(_SHELLS.search(node.value))
    if isinstance(node, ast.Call):  # windows_program(engines.CMD), str(...)
        return any(_base_name(a) in _SHELL_CONSTANTS or _is_shell(a) for a in node.args)
    return False


def _builds_text(node: ast.AST) -> bool:
    """Metin, çalışma anında değerle birleştirilerek mi kuruluyor? (f-string, %, +, .format)"""
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mod, ast.Add)):
        return not (isinstance(node.left, ast.Constant) and isinstance(node.right, ast.Constant))
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("format", "replace", "join"))


def test_k2_no_values_built_into_shell_command_lines():
    bad = []
    for rel, tree in _trees():
        for node in ast.walk(tree):
            if not isinstance(node, ast.List) or not node.elts or not _is_shell(node.elts[0]):
                continue
            for el in node.elts[1:]:
                if _builds_text(el):
                    bad.append(f"{rel}:{el.lineno}")
    assert not bad, (
        f"Kabuk/PowerShell komut satırına değer gömülüyor: {bad}. Betik sabit kalır, değer ortam "
        "değişkeniyle ya da ayrı argümanla geçer (GUVENLIK_KURALLARI.md, K2).")


def test_k2_batch_files_never_expand_arguments():
    """cmd.exe `%*` / `%1` değerini satıra metin olarak açar: kısayola sürüklenen `a&calc.pdf`
    komut çalıştırır (M-06). Depodaki toplu iş dosyaları argüman almaz; `%~dp0` (betiğin kendi
    klasörü) serbesttir."""
    bad = []
    for path in sorted([*ROOT.glob("*.bat"), *ROOT.glob("*.cmd"), *ROOT.glob("paket/**/*.cmd"),
                        *ROOT.glob("kurulum/**/*.bat"), *ROOT.glob("kurulum/**/*.cmd")]):
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"%\*|%~?[1-9]|%~[a-z]*[1-9]", line):
                bad.append(f"{path.relative_to(ROOT)}:{no}")
    assert not bad, f"Toplu iş dosyası argüman genişletiyor: {bad} (K2, M-06)"


# Elle tırnak kaçışının bilinçli istisnaları: (modül, fonksiyon) → gerekçe.
HAND_ESCAPE_ALLOWED = {
    ("src/toolia/kurulum.py", "_desktop_exec_quote"):
        "Linux .desktop `Exec=` biçimi: kabuk değil, freedesktop belirtimine göre kaçış",
}


def test_k2_no_hand_written_quote_escaping():
    """`text.replace("'", "''")` ile elle kaçış: PowerShell `’` gibi başka tırnakları da tanır
    (G-01). Değer betiğe hiç girmemeli."""
    bad = []
    for rel, tree in _trees():
        for func in ast.walk(tree):
            if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(func):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "replace" and node.args
                        and isinstance(node.args[0], ast.Constant)
                        and node.args[0].value in ("'", '"')
                        and (rel, func.name) not in HAND_ESCAPE_ALLOWED):
                    bad.append(f"{rel}:{node.lineno} ({func.name})")
    assert not bad, (f"Elle tırnak kaçışı: {sorted(set(bad))}. Değeri betiğe gömme; ortam "
                     "değişkeni ya da ayrı argüman kullan (GUVENLIK_KURALLARI.md, K2).")


# --- K9: ağ -------------------------------------------------------------------------------------

NETWORK_MODULES = {
    "src/toolia/update.py": "kullanıcı isteyince GitHub'daki son sürüm (yalnız sürüm bilgisi)",
    "src/toolia/cli.py": "kendi yerel sunucumuzun /api/health'i ve boş port arama",
    "src/toolia/desktop.py": "kendi yerel sunucumuzun /api/health'i ve boş port arama",
    "src/toolia/lan.py": "telefon modu: bu bilgisayarın yerel ağ adresini bulmak (paket çıkmaz)",
    "paket/derle.py": "paket derlerken python.org'dan gömülü Python (geliştirici)",
}
_NET_MODULES = {"socket", "http", "urllib3", "httpx", "requests", "aiohttp", "ftplib", "smtplib"}
_NET_CALLS = {"urlopen", "create_connection", "HTTPConnection", "HTTPSConnection"}


def test_k9_only_listed_modules_touch_the_network():
    found: dict[str, set[str]] = {}
    for rel, tree in _trees():
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            elif isinstance(node, ast.Call) and _base_name(node.func) in _NET_CALLS:
                names = [_base_name(node.func)]
            for name in names:
                if name.split(".")[0] in _NET_MODULES or name in _NET_CALLS:
                    found.setdefault(rel, set()).add(name)
    unknown = {m: sorted(n) for m, n in found.items() if m not in NETWORK_MODULES}
    assert not unknown, (
        f"Bu modüller ağa çıkabiliyor ama izin listesinde yok: {unknown}. Toolia kullanıcı "
        "açıkça istemedikçe ağa çıkmaz (GUVENLIK_KURALLARI.md, K9); gerekiyorsa "
        "NETWORK_MODULES'a gerekçesiyle ekle.")
    stale = sorted(set(NETWORK_MODULES) - set(found))
    assert not stale, f"Artık ağa çıkmayan modüller listeden çıkarılmalı: {stale}"


# --- K6: betiği çalışan belge file:// kökeninde açılmaz ------------------------------------------

# `serve` verilmeyen sayfa belgeyi `file:` adresinden açar; `serve` verilince `file:` kapalıdır.
FILE_ORIGIN_MODULES = {
    "src/toolia/convert/markdown/render.py": "sayfada yalnız kendi nonce'lu betiklerimiz çalışır",
}


def test_k6_only_markdown_opens_a_file_address():
    found = set()
    for rel, tree in _trees():
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and _base_name(node.func) == "new_offline_page"
                    and len(node.args) < 4 and "serve" not in {k.arg for k in node.keywords}):
                found.add(rel)
    assert found == set(FILE_ORIGIN_MODULES), (
        f"Belgeyi `file:` adresinden açan modüller: {sorted(found)}. Betiği çalışan belge sanal "
        "kökenden sunulur (GUVENLIK_KURALLARI.md, K6 ve K10).")


# --- K7: API uçları -----------------------------------------------------------------------------

# Her uç bilinçli olarak sınıflandırılır. "yerel": yalnız bu bilgisayardan (require_local ya da
# _is_local). "lan": eşleşmiş telefon da çağırabilir; dosya/iş sahibi yalıtımı depoda
# (`access.can_see`) olmalı. Yeni uç eklenince bu test kırmızıya döner: sınıfını seç.
ROUTES = {
    "GET /api/health": "lan",  # oturumsuz; yalnız uygulama adı ve sürüm
    "GET /api/session": "lan",  # telefon eşleşmesi kendi kurallarıyla
    "GET /api/engines": "lan",  # cihaza yol yok, yeniden yoklama yok (M-03)
    "GET /api/update": "lan",  # cihaz için hata (access.is_device; M-03)
    "GET /api/lan": "yerel",
    "DELETE /api/lan/devices": "yerel",
    "GET /{path:path}": "lan",  # arayüz dosyaları; telefon eşleşmesi burada
    "GET /api/fonts": "lan",
    "GET /api/fonts/{key}/file": "lan",
    "GET /api/signatures": "lan",
    "POST /api/signatures": "lan",
    "POST /api/files": "lan",
    "GET /api/files": "lan",
    "GET /api/files/{file_id}": "lan",
    "GET /api/files/{file_id}/text": "lan",
    "GET /api/files/{file_id}/raw": "lan",
    "GET /api/files/{file_id}/download": "lan",
    "POST /api/files/{file_id}/password": "lan",
    "GET /api/files/{file_id}/info": "lan",
    "POST /api/files/{file_id}/undo": "lan",
    "POST /api/files/{file_id}/pin": "lan",
    "POST /api/files/{file_id}/rename": "lan",
    "DELETE /api/files/{file_id}": "lan",
    "GET /api/files/{file_id}/thumb/{page_num}": "lan",
    "GET /api/zip": "lan",
    "POST /api/jobs": "lan",  # install_engine ve tex_to_pdf işleri burada yerele kısıtlı
    "GET /api/jobs": "lan",
    "GET /api/jobs/{job_id}": "lan",
    "POST /api/jobs/{job_id}/cancel": "lan",
    "GET /api/jobs/{job_id}/events": "lan",
    "POST /api/md/preview": "lan",
    "GET /api/md/asset/{token}": "lan",
    "GET /api/md/mermaid/mermaid-offline.js": "lan",  # sabit, yerleşik betik; yol girdisi yok
    "GET /api/settings": "lan",  # cihaza yol yok (M-03)
    "PUT /api/settings": "yerel",
    "POST /api/restart": "yerel",
    "POST /api/pick-folder": "yerel",
    "POST /api/files/{file_id}/reveal": "yerel",
    "POST /api/client-error": "lan",
    # Şablonlar: cihaz kendi klasöründe (routes_snippets._store, G-11).
    "GET /api/md/snippets": "lan",
    "POST /api/md/snippets": "lan",
    "PUT /api/md/snippets/{name}": "lan",
    "DELETE /api/md/snippets/{name}": "lan",
    # Reçeteler: cihaz yalnız yerleşikleri görür (yol yok); özel reçete yazma/silme yerel.
    "GET /api/recipes": "lan",
    "POST /api/recipes": "yerel",
    "DELETE /api/recipes/{recipe_id}": "yerel",
}
_METHODS = {"get", "post", "put", "delete", "patch"}


def _routes() -> dict[str, bool]:
    """'YÖNTEM /yol' → gövdede yerel denetim (require_local ya da _is_local) var mı."""
    out = {}
    for path in sorted((ROOT / "src" / "toolia" / "api").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        prefix = ""
        for node in ast.walk(tree):  # router = APIRouter(prefix="/api/...")
            if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                    and any(isinstance(t, ast.Name) and t.id == "router" for t in node.targets)):
                for kw in node.value.keywords:
                    if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                        prefix = kw.value.value
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                        and dec.func.attr in _METHODS and dec.args
                        and isinstance(dec.args[0], ast.Constant)):
                    called = {_base_name(c.func) for c in ast.walk(node) if isinstance(c, ast.Call)}
                    key = f"{dec.func.attr.upper()} {prefix}{dec.args[0].value}"
                    out[key] = bool(called & {"require_local", "_is_local"})
    return out


def test_k7_every_api_route_is_classified():
    routes = _routes()
    new = sorted(set(routes) - set(ROUTES))
    assert not new, (
        f"Sınıflandırılmamış API uçları: {new}. ROUTES'a 'yerel' ya da 'lan' olarak ekle; "
        "'lan' ise sahip yalıtımını depoda sağla (GUVENLIK_KURALLARI.md, K7).")
    gone = sorted(set(ROUTES) - set(routes))
    assert not gone, f"Artık olmayan uçlar ROUTES'tan çıkarılmalı: {gone}"
    wrong = sorted(k for k, cls in ROUTES.items() if cls == "yerel" and not routes[k])
    assert not wrong, f"'yerel' sayılan ama yerel denetimi olmayan uçlar: {wrong}"


# --- K11: dağıtım zinciri -----------------------------------------------------------------------

# pip-audit'in atladığı açıklar: (paket, açığın olduğu son sürüm, gerekçe). Yalnız düzeltilmiş
# sürümü olmayan ve Toolia'nın ulaşmadığı kod için; kilitteki sürüm değişince test istisnayı
# kaldırmayı ister.
IGNORED_VULNS = {
    "GHSA-rr9w-vmjp-9cg9": (
        "pillow", "13.0.0", "CVE-2026-137940: yalnız PIL.ImageMath bölme/mod; Toolia kullanmıyor"),
}


def test_k11_audit_exceptions_are_listed_and_still_needed():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    ignored = set(re.findall(r"--ignore-vuln[ =](\S+)", ci))
    assert ignored == set(IGNORED_VULNS), "ci.yml ile IGNORED_VULNS aynı olmalı"
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    for vuln, (package, version, _) in IGNORED_VULNS.items():
        locked = re.search(rf'name = "{package}"\nversion = "([^"]+)"', lock)
        assert locked and locked.group(1) == version, (
            f"{package} değişmiş: {vuln} istisnasını kaldır ve yeniden dene")


def test_k11_imagemath_is_not_used():
    """Pillow istisnasının dayanağı (GHSA-rr9w-vmjp-9cg9)."""
    used = []
    for name, tree in _trees():
        for node in ast.walk(tree):
            names = [_base_name(node)]
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [getattr(node, "module", "") or "", *(a.name for a in node.names)]
            if any("ImageMath" in n for n in names):
                used.append(f"{name}:{node.lineno}")
    assert not used, f"PIL.ImageMath kullanılıyor: {used}"


def test_k11_github_actions_are_pinned_to_commits():
    """Değişken etiket (`@v4`) eylemin sahibi ya da ele geçireni tarafından başka koda
    taşınabilir; CI sırlarına ve pakete ulaşır (GUVENLIK_DENETIM_RAPORU.md, M-06)."""
    bad = []
    for wf in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
        for i, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
            m = re.search(r"uses:\s*([^\s#]+)", line)
            if m and not m.group(1).startswith("./") and not re.search(r"@[0-9a-f]{40}$",
                                                                     m.group(1)):
                bad.append(f"{wf.name}:{i} {m.group(1)}")
    assert not bad, f"SHA'ya sabitlenmemiş eylemler: {bad} (GUVENLIK_KURALLARI.md, K11)"
