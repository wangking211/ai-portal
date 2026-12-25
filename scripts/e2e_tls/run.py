from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
FRONTEND = ROOT / "frontend"
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from certs import generate_test_certs  # noqa: E402

sys.path.insert(0, str(SRC))
from ai_portal.dns_alias import install_dns_alias  # noqa: E402

PORTS = (8100, 8080, 3010, 8201, 8202)


def _tls_port() -> int:
    return int(os.environ.get("AI_PORTAL_TLS_PORT", "443"))


def _http_port() -> int:
    return int(os.environ.get("AI_PORTAL_HTTP_PORT", "80"))


def _port_listening(port: int) -> bool:
    sock = socket.socket()
    sock.settimeout(0.3)
    try:
        sock.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _popen(args: list[str], *, cwd: Path, env: dict[str, str]) -> subprocess.Popen:
    kwargs: dict = {"cwd": cwd, "env": env}
    if os.name != "nt":
        kwargs["start_new_session"] = True
    return subprocess.Popen(args, **kwargs)


def _stop(proc: subprocess.Popen | None) -> None:
    if not proc or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], check=False, capture_output=True)
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
        return
    try:
        os.killpg(proc.pid, 15)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()


def _wait_http(url: str, *, timeout: float = 40.0, host: str | None = None, verify: str | bool = True, expect_body: str | None = None) -> None:
    deadline = time.time() + timeout
    last = ""
    headers = {"Host": host} if host else None
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=5.0, headers=headers, trust_env=False, verify=verify)
            body = response.text.replace(" ", "")
            expected = None if expect_body is None else expect_body.replace(" ", "")
            if response.status_code < 500 and (expected is None or expected in body):
                return
            last = f"status {response.status_code} body={response.text[:120]!r}"
        except Exception as exc:
            last = str(exc)
        time.sleep(0.25)
    raise SystemExit(f"not ready: {url} ({last})")


def _install_ca(ca_pem: Path) -> dict[str, str]:
    detail = {"windowsUserRoot": "not-used", "linuxNss": "skipped", "browserTrust": "spki-pin"}
    if os.name == "nt":
        return detail
    nss = Path.home() / ".pki" / "nssdb"
    nss.mkdir(parents=True, exist_ok=True)
    subprocess.run(["certutil", "-d", f"sql:{nss}", "-N", "--empty-password"], check=False, capture_output=True)
    added = subprocess.run(
        ["certutil", "-d", f"sql:{nss}", "-A", "-t", "C,,", "-n", "portal-test-ca", "-i", str(ca_pem)],
        capture_output=True,
        text=True,
    )
    if added.returncode != 0:
        raise SystemExit(f"failed to trust test CA in NSS: {added.stdout} {added.stderr}")
    detail["linuxNss"] = "installed"
    detail["browserTrust"] = "nss-ca"
    return detail


def _remove_ca() -> None:
    if os.name == "nt":
        return
    nss = Path.home() / ".pki" / "nssdb"
    subprocess.run(["certutil", "-d", f"sql:{nss}", "-D", "-n", "portal-test-ca"], check=False, capture_output=True)


def _probe_tls(ca_pem: Path, tls_port: int) -> dict[str, str]:
    context = ssl.create_default_context(cafile=str(ca_pem))
    with socket.create_connection(("127.0.0.1", tls_port), timeout=5) as sock:
        with context.wrap_socket(sock, server_hostname="auth.portal.test") as tls:
            cert = tls.getpeercert()
            cipher = tls.cipher()
    return {
        "peerSubject": str(cert.get("subject")),
        "cipher": cipher[0] if cipher else "",
        "tlsVersion": cipher[1] if cipher else "",
        "default443": tls_port == 443,
    }


def main() -> None:
    tls_port = _tls_port()
    http_port = _http_port()
    occupied = [port for port in (*PORTS, tls_port, http_port) if _port_listening(port)]
    if occupied:
        raise SystemExit(f"ports already in use: {occupied}")
    work = Path(tempfile.mkdtemp(prefix="portal-tls-"))
    data_dir = work / "data"
    certs = generate_test_certs(work / "certs")
    evidence_dir = ROOT / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    for name in ("003b-tls-results.json", "003b-tls-cookies.json", "003b-tls-run-meta.json", "003b-tls-revoke.json", "scan-summary.json"):
        (evidence_dir / name).unlink(missing_ok=True)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    env["APP_ENV"] = "test"
    env["DEMO_SEED"] = "true"
    env["LOCAL_RP_ENABLED"] = "true"
    env["INDEPENDENT_RP_ENABLED"] = "true"
    env["AI_PORTAL_DATA"] = str(data_dir)
    env["AI_PORTAL_IDENTITY_DATA"] = str(data_dir / "identity")
    env["AI_PORTAL_FRONTEND_PORT"] = "3010"
    env["AI_PORTAL_AUTH_ISSUER"] = "https://auth.portal.test" if tls_port == 443 else f"https://auth.portal.test:{tls_port}"
    env["AI_PORTAL_DIRECTORY_BASE"] = env["AI_PORTAL_AUTH_ISSUER"]
    env["AI_PORTAL_PUBLIC_BASE"] = "https://www.portal.test" if tls_port == 443 else f"https://www.portal.test:{tls_port}"
    env["PORTAL_API_BASE"] = "http://127.0.0.1:8080"
    env["AI_PORTAL_CANONICAL_SCHEME"] = "https"
    env["AI_PORTAL_COOKIE_SECURE"] = "true"
    env["AI_PORTAL_TRUST_INGRESS"] = "1"
    env["AI_PORTAL_DNS_ALIAS"] = "*.portal.test=127.0.0.1"
    env["AI_PORTAL_TLS_CA_FILE"] = certs["ca"]
    env["SSL_CERT_FILE"] = certs["ca"]
    env["NODE_EXTRA_CA_CERTS"] = certs["ca"]
    env["REQUESTS_CA_BUNDLE"] = certs["ca"]
    origins = [
        "www.portal.test",
        "edu.portal.test",
        "lab.portal.test",
        "talent.portal.test",
        "app.portal.test",
        "admin.portal.test",
    ]
    suffix = "" if tls_port == 443 else f":{tls_port}"
    env["AI_PORTAL_FRONTEND_ORIGINS"] = ",".join(f"https://{host}{suffix}" for host in origins)
    env["AI_PORTAL_COURSE_RP_BASE"] = f"https://course.portal.test{suffix}"
    env["AI_PORTAL_TUTOR_RP_BASE"] = f"https://tutor.portal.test{suffix}"
    env["AI_PORTAL_RP_PUBLIC_BASE"] = env["AI_PORTAL_COURSE_RP_BASE"]
    env["NO_PROXY"] = "127.0.0.1,localhost,.portal.test"
    env["HTTP_PROXY"] = ""
    env["HTTPS_PROXY"] = ""
    env["ALL_PROXY"] = ""
    os.environ.update({key: env[key] for key in ("AI_PORTAL_DNS_ALIAS", "AI_PORTAL_TLS_CA_FILE", "SSL_CERT_FILE")})
    install_dns_alias()
    npm = "npm.cmd" if os.name == "nt" else "npm"
    node = "node.exe" if os.name == "nt" else "node"
    procs: list[subprocess.Popen] = []
    ca_trust = {}
    ca_installed = False
    cleanup_error = None
    try:
        if os.environ.get("AI_PORTAL_E2E_SKIP_BUILD") != "1":
            subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)
        procs.append(_popen([sys.executable, "-m", "ai_portal.auth_app"], cwd=ROOT, env=env))
        _wait_http("http://127.0.0.1:8100/health", expect_body='"service": "auth"')
        procs.append(_popen([sys.executable, "-m", "ai_portal.portal_app"], cwd=ROOT, env=env))
        _wait_http("http://127.0.0.1:8080/health", expect_body='"service": "portal"')
        course_env = env.copy()
        course_env["AI_PORTAL_RP_KIND"] = "course"
        course_env["AI_PORTAL_RP_PUBLIC_BASE"] = env["AI_PORTAL_COURSE_RP_BASE"]
        tutor_env = env.copy()
        tutor_env["AI_PORTAL_RP_KIND"] = "tutor"
        tutor_env["AI_PORTAL_RP_PUBLIC_BASE"] = env["AI_PORTAL_TUTOR_RP_BASE"]
        procs.append(_popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=course_env))
        procs.append(_popen([sys.executable, "-m", "ai_portal.local_rp_app"], cwd=ROOT, env=tutor_env))
        _wait_http("http://127.0.0.1:8201/health", expect_body='"rp":"course"')
        _wait_http("http://127.0.0.1:8202/health", expect_body='"rp":"tutor"')
        token = (data_dir / "proxy.token").read_text(encoding="utf-8").strip()
        front_env = env.copy()
        front_env["AI_PORTAL_PROXY_TOKEN"] = token
        procs.append(_popen([npm, "run", "start", "--", "--port", "3010"], cwd=FRONTEND, env=front_env))
        _wait_http("http://127.0.0.1:3010/", host="www.portal.test", expect_body="知习行")
        procs.append(
            _popen(
                [
                    sys.executable,
                    str(SCRIPTS / "ingress.py"),
                    "--cert",
                    certs["cert"],
                    "--key",
                    certs["key"],
                    "--tls-port",
                    str(tls_port),
                    "--http-port",
                    str(http_port),
                ],
                cwd=ROOT,
                env=env,
            )
        )
        public = "https://www.portal.test" if tls_port == 443 else f"https://www.portal.test:{tls_port}"
        _wait_http(public + "/", verify=certs["ca"], expect_body="知习行")
        _wait_http("http://127.0.0.1:8080/ready", expect_body='"status": "ready"')
        discovery = httpx.get(
            ("https://auth.portal.test" if tls_port == 443 else f"https://auth.portal.test:{tls_port}") + "/.well-known/openid-configuration",
            timeout=10.0,
            trust_env=False,
            verify=certs["ca"],
        )
        discovery.raise_for_status()
        issuer = discovery.json().get("issuer")
        untrusted_verify_failed = False
        try:
            httpx.get(
                ("https://auth.portal.test" if tls_port == 443 else f"https://auth.portal.test:{tls_port}") + "/health",
                timeout=5.0,
                trust_env=False,
                verify=True,
            )
        except Exception:
            untrusted_verify_failed = True
        if not untrusted_verify_failed:
            raise SystemExit("default trust store accepted the isolated test certificate")
        if issuer != env["AI_PORTAL_AUTH_ISSUER"]:
            raise SystemExit(f"issuer mismatch: {issuer}")
        http_redirect = httpx.get(
            f"http://www.portal.test{'' if http_port == 80 else f':{http_port}'}/api/public/site",
            timeout=10.0,
            trust_env=False,
            follow_redirects=False,
            headers={"Host": "www.portal.test"},
        )
        tls_probe = _probe_tls(Path(certs["ca"]), tls_port)
        e2e_env = env.copy()
        e2e_env["NODE_PATH"] = str(FRONTEND / "node_modules")
        e2e_env["AI_PORTAL_TLS_PORT"] = str(tls_port)
        probe_env = e2e_env.copy()
        for key in (
            "AI_PORTAL_TLS_SPKI",
            "AI_PORTAL_TLS_NEGATIVE_VERIFIED",
            "AI_PORTAL_TLS_CA_FILE",
            "SSL_CERT_FILE",
            "NODE_EXTRA_CA_CERTS",
            "REQUESTS_CA_BUNDLE",
        ):
            probe_env.pop(key, None)
        # The ingress is live, but browser CA trust is not installed yet.
        subprocess.run([node, str(SCRIPTS / "e2e_tls.mjs"), "--probe-untrusted"], cwd=ROOT, env=probe_env, check=True)
        e2e_env["AI_PORTAL_TLS_NEGATIVE_VERIFIED"] = "1"
        ca_trust = _install_ca(Path(certs["ca"]))
        ca_installed = os.name != "nt"
        if os.name == "nt":
            e2e_env["AI_PORTAL_TLS_SPKI"] = ",".join([certs["caSpkiSha256"], certs["leafSpkiSha256"]])
        else:
            e2e_env.pop("AI_PORTAL_TLS_SPKI", None)
        e2e_env["AI_PORTAL_PYTHON"] = sys.executable
        result = subprocess.run([node, str(SCRIPTS / "e2e_tls.mjs")], cwd=ROOT, env=e2e_env)
        meta = {
            "buildId": (FRONTEND / ".next" / "BUILD_ID").read_text(encoding="utf-8").strip(),
            "tlsPort": tls_port,
            "httpPort": http_port,
            "default443": tls_port == 443,
            "issuer": issuer,
            "caFingerprintSha256": certs["caFingerprintSha256"],
            "leafFingerprintSha256": certs["leafFingerprintSha256"],
            "caTrust": ca_trust,
            "tlsProbe": tls_probe,
            "httpRedirectStatus": http_redirect.status_code,
            "httpRedirectLocation": http_redirect.headers.get("location", "").split("?")[0],
            "requirementsLockSha256": _sha256(ROOT / "requirements.lock"),
            "packageLockSha256": _sha256(FRONTEND / "package-lock.json"),
            "ignoreHTTPSErrors": False,
            "verifyDisabled": False,
            "defaultTrustRejected": untrusted_verify_failed,
            "untrustedBrowserRejected": True,
            "caSpkiSha256": certs["caSpkiSha256"],
            "leafSpkiSha256": certs["leafSpkiSha256"],
        }
        (evidence_dir / "003b-tls-run-meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        if http_redirect.status_code not in {301, 302, 308} or "https://www.portal.test" not in (http_redirect.headers.get("location") or ""):
            raise SystemExit("http entry did not redirect to https")
        leaked = http_redirect.text or ""
        if "siteId" in leaked or "知习行" in leaked or "canonical" in leaked.lower():
            raise SystemExit("http redirect leaked API or page body")
        if result.returncode != 0:
            raise SystemExit(result.returncode)
        scan = subprocess.run([sys.executable, str(ROOT / "scripts" / "scan_evidence.py"), "--tls"], cwd=ROOT)
        if scan.returncode != 0:
            raise SystemExit(scan.returncode)
    finally:
        for proc in reversed(procs):
            _stop(proc)
        if ca_installed:
            _remove_ca()
        shutil.rmtree(work, ignore_errors=True)
        deadline = time.time() + 15
        while time.time() < deadline:
            busy = [port for port in (*PORTS, tls_port, http_port) if _port_listening(port)]
            if not busy:
                break
            time.sleep(0.2)
        else:
            cleanup_error = f"ports still in use after cleanup: {[port for port in (*PORTS, tls_port, http_port) if _port_listening(port)]}"
        if cleanup_error:
            raise SystemExit(cleanup_error)


if __name__ == "__main__":
    main()
