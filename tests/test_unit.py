from ai_portal.hosts import normalize_host, resolve_request_host
from ai_portal.passwords import hash_password, verify_password
from ai_portal.sanitize import sanitize_contact, sanitize_text


def test_password_roundtrip():
    stored = hash_password("PortalDemo!23")
    assert stored.startswith("pbkdf2_sha256$")
    assert verify_password("PortalDemo!23", stored)
    assert not verify_password("wrong-password", stored)


def test_unknown_forwarded_host_is_ignored_without_trusted_proxy():
    host = resolve_request_host(
        host_header="www.example.test",
        forwarded_host="edu.example.test",
        trusted_proxy=False,
    )
    assert host == "www.example.test"


def test_loopback_can_forward_host_in_dev():
    host = resolve_request_host(
        host_header="127.0.0.1",
        forwarded_host="edu.example.test",
        trusted_proxy=False,
        client_ip="127.0.0.1",
        allow_internal_forwarded=True,
    )
    assert host == "edu.example.test"


def test_untrusted_proxy_cidr_cannot_forward_host():
    host = resolve_request_host(
        host_header="www.example.test",
        forwarded_host="edu.example.test",
        trusted_proxy=True,
        client_ip="8.8.8.8",
        trusted_cidrs=("10.0.0.0/8",),
    )
    assert host == "www.example.test"


def test_normalize_host_strips_port():
    assert normalize_host("WWW.EXAMPLE.TEST:8080") == "www.example.test"


def test_sanitize_rejects_script_and_invalid_contact():
    assert "<" not in sanitize_text("<script>alert(1)</script>课程咨询", max_length=500)
    try:
        sanitize_contact("not a contact")
        raise AssertionError("expected invalid contact")
    except ValueError:
        pass
