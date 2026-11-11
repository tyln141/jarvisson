"""Safe project inspection and verification tools for JARVIS Windows.

The tools inspect only the JARVIS project directory.  They skip credential
files and generated folders, never execute application source during static
analysis, and write bounded Markdown reports under ``reports/``.

When explicitly requested, ``verify_project`` runs only the project's
``tests/test*.py`` files through a fixed ``unittest discover`` command.  The
test process is isolated from the current process, has a timeout, does not
use a shell, and its output is redacted before it is written to a report.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import re
import sys
import time

from actions.proc import run_cancellable


BASE_DIR = Path(__file__).resolve().parents[1]
REPORT_DIR = BASE_DIR / "reports"
TEST_DIR = BASE_DIR / "tests"

EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "__pycache__", "node_modules", "dist", "build",
    ".pytest_cache", ".mypy_cache", ".idea", ".vscode", "reports", "backups",
    "windows.-.jarvis.v3",
}
EXCLUDED_NAMES = {
    ".env", ".env.local", ".env.production", "api_keys.json",
    "credentials.json", "token.json", "secrets.json",
}
ALLOWED_SUFFIXES = {
    ".py", ".md", ".txt", ".toml", ".ini", ".cfg", ".json",
    ".yaml", ".yml", ".ps1", ".bat", ".cmd",
}
MAX_FILES = 250
MAX_FILE_BYTES = 200_000
MAX_REPORT_CHARS = 150_000  # output-size bound only; the project grew past 60k and the report tail was cut
MAX_FINDINGS = 300
MAX_TEST_TIMEOUT_SECONDS = 120
MAX_TEST_OUTPUT_CHARS = 12_000

_SENSITIVE_TEXT_RE = re.compile(
    r"(?i)(?:AIza[0-9a-z_-]{20,}|sk-[0-9a-z_-]{16,}|gh[pousr]_[0-9a-z_-]{20,}|"
    r"xox[baprs]-[0-9a-z-]{10,}|ya29\.[0-9a-z_-]{20,})"
)
_SENSITIVE_ASSIGNMENT_RE = re.compile(
    r"(?i)(\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|secret|"
    r"client[_-]?secret|private[_-]?key)\b\s*[:=]\s*)([^,;\n]+)"
)
_MARKER_RE = re.compile(r"(?i)\b(?:TODO|FIXME|XXX)\b")


@dataclass(frozen=True)
class Finding:
    """A source finding with a stable file and line location."""

    path: str
    line: int
    column: int
    severity: str
    rule: str
    message: str
    recommendation: str


@dataclass(frozen=True)
class PythonFileAnalysis:
    path: str
    line_count: int
    imports: tuple[str, ...]
    definitions: tuple[str, ...]
    findings: tuple[Finding, ...]
    syntax_error: bool = False


@dataclass(frozen=True)
class TestRun:
    status: str
    discovered_files: tuple[str, ...]
    return_code: int | None
    duration_seconds: float
    output: str
    command: tuple[str, ...]


def _candidate_paths():
    """Walk eligible directory trees, pruning generated/private folders."""
    for root, dirs, files in os.walk(BASE_DIR, followlinks=False):
        dirs[:] = [
            d for d in dirs
            if d.lower() not in EXCLUDED_DIRS
            and not (Path(root) / d).is_symlink()
            and not (Path(root) / d / "pyvenv.cfg").is_file()  # any virtualenv, whatever its name
        ]
        for name in files:
            yield Path(root) / name


def _is_safe_file(path: Path) -> bool:
    """Return whether ``path`` is a bounded, non-secret project file."""
    try:
        if path.is_symlink():
            return False
        resolved = path.resolve(strict=True)
        root = BASE_DIR.resolve()
        if root not in resolved.parents:
            return False
        if not resolved.is_file() or resolved.is_symlink():
            return False
        if resolved.name.lower() in EXCLUDED_NAMES or resolved.suffix.lower() == ".pem":
            return False
        if resolved.suffix.lower() not in ALLOWED_SUFFIXES:
            return False
        if any(part.lower() in EXCLUDED_DIRS for part in resolved.relative_to(root).parts):
            return False
        if any((parent / "pyvenv.cfg").is_file() for parent in resolved.parents if root in parent.parents):
            return False
        if resolved.stat().st_size > MAX_FILE_BYTES:
            return False
        return True
    except (OSError, ValueError):
        return False


def _relative(path: Path) -> str:
    return path.resolve().relative_to(BASE_DIR.resolve()).as_posix()


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _redact_text(value: str, limit: int = MAX_TEST_OUTPUT_CHARS) -> str:
    """Redact common credential-shaped values before report/output exposure."""
    value = _SENSITIVE_TEXT_RE.sub("<redacted-secret>", value)
    value = _SENSITIVE_ASSIGNMENT_RE.sub(r"\1<redacted-value>", value)
    if len(value) > limit:
        value = value[:limit] + "\n[Çıktı rapor sınırı nedeniyle kısaltıldı.]"
    return value


def _is_sensitive_name(name: str) -> bool:
    lowered = name.lower()
    return any(
        marker in lowered
        for marker in ("api_key", "apikey", "token", "password", "secret", "credential")
    )


def list_project_files() -> str:
    """List readable project files without exposing credential files."""
    files = []
    for path in _candidate_paths():
        if _is_safe_file(path):
            files.append(_relative(path))
            if len(files) >= MAX_FILES:
                break
    files.sort()
    return (
        f"Proje kökü: {BASE_DIR}\n"
        f"İncelenebilir dosya sayısı: {len(files)}"
        + ("\nDosyalar:\n" + "\n".join(files) if files else "\nİncelenebilir dosya bulunamadı.")
    )


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _call_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return ""


class _PythonFindingVisitor(ast.NodeVisitor):
    """Conservative AST checks; findings are review leads unless syntax fails."""

    def __init__(self, path: str):
        self.path = path
        self.findings: list[Finding] = []

    def add(self, node: ast.AST, severity: str, rule: str, message: str, recommendation: str):
        if len(self.findings) >= MAX_FINDINGS:
            return
        self.findings.append(
            Finding(
                path=self.path,
                line=max(1, int(getattr(node, "lineno", 1))),
                column=max(1, int(getattr(node, "col_offset", 0)) + 1),
                severity=severity,
                rule=rule,
                message=message,
                recommendation=recommendation,
            )
        )

    def visit_ExceptHandler(self, node: ast.ExceptHandler):
        if node.type is None or (
            isinstance(node.type, ast.Name) and node.type.id == "Exception"
        ):
            self.add(
                node,
                "REVIEW",
                "PY-WIDE-EXCEPT",
                "Geniş kapsamlı exception yakalama bulundu; gerçek hata bağlamı doğrulanmalı.",
                "Mümkünse beklenen exception türlerini ayrı ayrı yakalayın ve beklenmeyen hataları görünür bırakın.",
            )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call):
        name = _call_name(node.func)
        if name in {"eval", "exec", "builtins.eval", "builtins.exec"}:
            self.add(
                node,
                "REVIEW",
                "PY-DYNAMIC-EXEC",
                f"Dinamik kod çalıştırma çağrısı bulundu: `{name}`.",
                "Kullanıcı girdisini doğrudan kod olarak çalıştırmayın; güvenli bir ayrıştırıcı veya sabit komut kümesi kullanın.",
            )
        if name in {"os.system", "subprocess.run", "subprocess.call", "subprocess.Popen", "subprocess.check_output"}:
            for keyword in node.keywords:
                if keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True:
                    self.add(
                        keyword,
                        "REVIEW",
                        "PY-SHELL-TRUE",
                        f"`{name}` çağrısında `shell=True` bulundu.",
                        "Komut ve argümanları shell kullanmadan liste olarak geçin; dış girdiyi doğrulayın.",
                    )
        if name in {"requests.get", "requests.post", "requests.request", "httpx.get", "httpx.post"}:
            for keyword in node.keywords:
                if keyword.arg == "verify" and isinstance(keyword.value, ast.Constant) and keyword.value.value is False:
                    self.add(
                        keyword,
                        "REVIEW",
                        "PY-TLS-VERIFY-OFF",
                        "HTTP çağrısında TLS doğrulaması kapatılmış görünüyor.",
                        "Üretimde sertifika doğrulamasını açık tutun; istisnayı yalnızca kontrollü geliştirme ortamında belgeleyin.",
                    )
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute):
        if node.attr == "CERT_NONE":
            self.add(
                node,
                "REVIEW",
                "PY-TLS-CERT-NONE",
                "TLS sertifika doğrulamasını devre dışı bırakabilecek `CERT_NONE` kullanımı bulundu.",
                "Varsayılan sertifika doğrulamasını koruyun ve özel CA gerekiyorsa açıkça yapılandırın.",
            )
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign):
        targets = [target.id for target in node.targets if isinstance(target, ast.Name)]
        if any(_is_sensitive_name(target) for target in targets):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str) and node.value.value.strip():
                self.add(
                    node,
                    "REVIEW",
                    "PY-HARDCODED-SECRET",
                    "Gizli bilgi taşıyabilecek bir değişkene sabit metin atanmış görünüyor; değer rapora yazılmadı.",
                    "Anahtarları kaynak kodu yerine yerel yapılandırma veya ortam değişkenlerinden okuyun.",
                )
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign):
        target = node.target.id if isinstance(node.target, ast.Name) else ""
        if _is_sensitive_name(target) and isinstance(node.value, ast.Constant):
            if isinstance(node.value.value, str) and node.value.value.strip():
                self.add(
                    node,
                    "REVIEW",
                    "PY-HARDCODED-SECRET",
                    "Gizli bilgi taşıyabilecek bir değişkene sabit metin atanmış görünüyor; değer rapora yazılmadı.",
                    "Anahtarları kaynak kodu yerine yerel yapılandırma veya ortam değişkenlerinden okuyun.",
                )
        self.generic_visit(node)


def _scan_python_file(path: Path) -> PythonFileAnalysis:
    rel = _relative(path)
    try:
        source = _read_text(path)
    except OSError as exc:
        finding = Finding(
            path=rel,
            line=1,
            column=1,
            severity="ERROR",
            rule="PY-READ",
            message=f"Python dosyası okunamadı: {type(exc).__name__}.",
            recommendation="Dosya izinlerini ve kodlama ayarlarını kontrol edin.",
        )
        return PythonFileAnalysis(rel, 0, (), (), (finding,), True)

    lines = source.splitlines()
    marker_findings = [
        Finding(
            path=rel,
            line=index,
            column=max(1, match.start() + 1),
            severity="INFO",
            rule="PY-MARKER",
            message=f"Bakım işareti bulundu: `{match.group(0).upper()}`.",
            recommendation="İşaretin hâlâ geçerli olup olmadığını ve ilgili işin test kapsamını değerlendirin.",
        )
        for index, line in enumerate(lines, start=1)
        for match in [_MARKER_RE.search(line)]
        if match
    ]

    try:
        tree = ast.parse(source, filename=rel)
    except SyntaxError as exc:
        line = max(1, int(exc.lineno or 1))
        finding = Finding(
            path=rel,
            line=line,
            column=max(1, int(exc.offset or 1)),
            severity="ERROR",
            rule="PY-SYNTAX",
            message="Python sözdizimi çözümlenemedi.",
            recommendation="Sözdizimi hatasını giderin; dosya çalıştırılmadan önce `py_compile` ile doğrulayın.",
        )
        return PythonFileAnalysis(rel, len(lines), (), (), tuple(marker_findings + [finding]), True)

    visitor = _PythonFindingVisitor(rel)
    visitor.visit(tree)
    findings = tuple((visitor.findings + marker_findings)[:MAX_FINDINGS])
    imports: list[str] = []
    definitions: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or "."
            imports.extend(f"{module}.{alias.name}" for alias in node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            definitions.append(f"{node.name}:{node.lineno}")
    return PythonFileAnalysis(
        rel,
        len(lines),
        tuple(imports[:24]),
        tuple(definitions[:40]),
        findings,
        False,
    )


def _discover_test_files() -> tuple[str, ...]:
    """Discover only safe ``tests/test*.py`` files, without importing them."""
    if not TEST_DIR.is_dir() or TEST_DIR.is_symlink():
        return ()
    discovered: list[str] = []
    try:
        candidates = TEST_DIR.rglob("test*.py")
    except OSError:
        return ()
    for path in candidates:
        if path.is_file() and not path.is_symlink() and _is_safe_file(path):
            discovered.append(_relative(path))
    return tuple(sorted(set(discovered)))


def _test_environment() -> dict[str, str]:
    """Build a minimal environment without copying credential-shaped values."""
    keep = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC"}
    env = {key: value for key, value in os.environ.items() if key.upper() in keep}
    env.update(
        {
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "JARVIS_TEST_MODE": "1",
        }
    )
    return env


def _clamp_timeout(value: int | float | str | None) -> int:
    try:
        requested = int(value or 60)
    except (TypeError, ValueError):
        requested = 60
    return max(1, min(requested, MAX_TEST_TIMEOUT_SECONDS))


def _run_controlled_tests(timeout_seconds: int | float | str | None = 60) -> TestRun:
    discovered = _discover_test_files()
    command = (
        sys.executable,
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests",
        "-p",
        "test*.py",
        "-t",
        ".",
        "-v",
    )
    if not discovered:
        return TestRun("SKIPPED", (), None, 0.0, "Güvenli test dosyası bulunamadı.", command)

    timeout = _clamp_timeout(timeout_seconds)
    started = time.monotonic()
    try:
        completed = run_cancellable(
            list(command), cwd=str(BASE_DIR), env=_test_environment(), timeout=timeout
        )
        duration = time.monotonic() - started
        combined = "\n".join(part for part in (completed.stdout, completed.stderr) if part)
        if completed.cancelled:
            return TestRun("CANCELLED", discovered, None, duration, _redact_text(combined), command)
        if completed.timed_out:
            return TestRun("TIMEOUT", discovered, None, duration, _redact_text(combined), command)
        status = "PASS" if completed.returncode == 0 else "FAIL"
        return TestRun(
            status,
            discovered,
            completed.returncode,
            duration,
            _redact_text(combined),
            command,
        )
    except OSError as exc:
        duration = time.monotonic() - started
        return TestRun(
            "ERROR",
            discovered,
            None,
            duration,
            f"Test süreci başlatılamadı: {type(exc).__name__}.",
            command,
        )


def _status_line(status: str) -> str:
    return {
        "PASS": "BAŞARILI",
        "FAIL": "BAŞARISIZ",
        "TIMEOUT": "ZAMAN AŞIMI",
        "SKIPPED": "ATLANDI",
        "ERROR": "HATA",
        "CANCELLED": "İPTAL EDİLDİ",
    }.get(status, status)


def _format_finding(finding: Finding) -> str:
    return (
        f"- [{finding.severity}] `{finding.path}:{finding.line}:{finding.column}` "
        f"`{finding.rule}` — {finding.message} Öneri: {finding.recommendation}"
    )


def _write_report(content: str) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / f"project-analysis-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.md"
    bounded = content if len(content) <= MAX_REPORT_CHARS else (
        content[:MAX_REPORT_CHARS] + "\n\n[Rapor güvenlik sınırı nedeniyle kısaltıldı.]"
    )
    out.write_text(_redact_text(bounded, MAX_REPORT_CHARS + 100), encoding="utf-8")
    return out


def analyze_project(
    query: str = "Genel kod incelemesi",
    run_tests: bool = False,
    test_timeout_seconds: int | float | str | None = 60,
) -> str:
    """Analyze safe Python sources and optionally run controlled project tests."""
    query = (query or "Genel kod incelemesi").strip()[:500]
    files = [path for path in _candidate_paths() if _is_safe_file(path)]
    files.sort(key=lambda path: _relative(path).lower())
    truncated = len(files) > MAX_FILES
    files = files[:MAX_FILES]

    py_files = [path for path in files if path.suffix.lower() == ".py"]
    analyses = [_scan_python_file(path) for path in py_files]
    all_findings = [finding for analysis in analyses for finding in analysis.findings]
    syntax_errors = sum(analysis.syntax_error for analysis in analyses)
    test_run = _run_controlled_tests(test_timeout_seconds) if run_tests else None

    lines = [
        "# JARVIS Proje İnceleme ve Doğrulama Raporu",
        "",
        f"- Oluşturulma: {datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"- İstek: {query}",
        f"- Proje kökü: `{BASE_DIR}`",
        f"- İncelenen dosya: {len(files)}",
        f"- Python dosyası: {len(py_files)}",
        f"- Sözdizimi durumu: {_status_line('FAIL' if syntax_errors else 'PASS')} ({syntax_errors} hata)",
        "- Güvenlik: `.env`, API anahtarı/kimlik bilgisi dosyaları, PEM dosyaları ve üretilmiş klasörler hariç tutuldu.",
        "- Statik bulgular kesin güvenlik açığı iddiası değildir; her bulgu dosya ve satır konumuyla inceleme önceliği verir.",
        "",
        "## Dosya envanteri",
    ]
    for path in files:
        rel = _relative(path)
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        lines.append(f"- `{rel}` ({size} bayt)")
    if truncated:
        lines.append(f"- Not: Güvenlik/performans sınırı nedeniyle en fazla {MAX_FILES} dosya listelendi.")

    lines.extend(["", "## Python kaynak analizi"])
    for analysis in analyses:
        lines.extend([
            "",
            f"### `{analysis.path}`",
            f"- Satır sayısı: {analysis.line_count}",
            "- İçe aktarımlar: " + (", ".join(analysis.imports) if analysis.imports else "yok"),
            "- Tanımlar: " + (", ".join(analysis.definitions) if analysis.definitions else "yok"),
        ])
        if analysis.findings:
            lines.append("- Bulgular:")
            lines.extend(_format_finding(finding) for finding in analysis.findings)
        else:
            lines.append("- Bulgular: Bu dosyada tanımlı statik kural bulgusu yok.")

    lines.extend(["", "## Bulgular özeti"])
    if all_findings:
        lines.append(f"- Toplam bulgu: {len(all_findings)}")
        for severity in ("ERROR", "REVIEW", "INFO"):
            count = sum(finding.severity == severity for finding in all_findings)
            if count:
                lines.append(f"- {severity}: {count}")
    else:
        lines.append("- Statik kural bulgusu yok.")

    lines.extend(["", "## Test keşfi ve çalıştırma"])
    if test_run is None:
        lines.append("- Durum: ATLANDI — Testler otomatik olarak çalıştırılmadı.")
        lines.append("- Test çalıştırmak için JARVIS doğrulama aracını veya `analyze_project` çağrısında `run_tests=true` seçeneğini kullanın.")
    else:
        lines.extend([
            f"- Durum: {_status_line(test_run.status)}",
            f"- Keşfedilen güvenli test dosyası: {len(test_run.discovered_files)}",
            f"- Test süreci dönüş kodu: {test_run.return_code if test_run.return_code is not None else 'yok'}",
            f"- Süre: {test_run.duration_seconds:.2f} saniye",
            "- Komut: `python -m unittest discover -s tests -p test*.py -t . -v`",
        ])
        if test_run.discovered_files:
            lines.extend(f"  - `{path}`" for path in test_run.discovered_files)
        if test_run.output.strip():
            lines.extend(["", "### Test çıktısı (redakte)", "```text", test_run.output.rstrip(), "```"])

    lines.extend([
        "",
        "## Doğrulama sınırları",
        "- Python kaynakları statik AST ile parse edildi; uygulama kaynak kodu analiz sırasında çalıştırılmadı.",
        "- Kontrollü test çalıştırma yalnızca güvenli `tests/test*.py` dosyalarını, sabit unittest komutunu ve süre sınırını kullanır.",
        "- PASS yalnızca süreç dönüş kodu 0 olduğunda raporlanır; test çalıştırılmadıysa başarı iddiası yapılmaz.",
        "- Gemini Live, mikrofon, ses çıkışı, dış servisler ve Windows masaüstü entegrasyonu bu raporla uçtan uca doğrulanmaz.",
    ])
    out = _write_report("\n".join(lines))

    if test_run is None:
        test_summary = "test çalıştırılmadı"
    else:
        test_summary = f"test durumu: {_status_line(test_run.status)}"
    return (
        f"Proje raporu oluşturuldu: {_relative(out)}. "
        f"{len(files)} dosya, {len(py_files)} Python dosyası, {len(all_findings)} bulgu; "
        f"sözdizimi: {_status_line('FAIL' if syntax_errors else 'PASS')}, {test_summary}."
    )


def verify_project(test_timeout_seconds: int | float | str | None = 60) -> str:
    """Run static parsing plus the controlled test suite and report actual state."""
    return analyze_project(
        query="Kontrollü proje doğrulaması",
        run_tests=True,
        test_timeout_seconds=test_timeout_seconds,
    )
