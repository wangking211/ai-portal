from pathlib import Path

import httpx

issuer = "http://127.0.0.1:8100"
redir = "http://127.0.0.1:8080/rp/alpha/callback"
cases = {
    "missing_pkce": f"{issuer}/oauth/authorize?response_type=code&client_id=rp-alpha&redirect_uri={redir}&scope=openid%20profile&state=s&nonce=n",
    "plain_pkce": f"{issuer}/oauth/authorize?response_type=code&client_id=rp-alpha&redirect_uri={redir}&scope=openid%20profile&state=s&nonce=n&code_challenge=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa&code_challenge_method=plain",
    "bad_redirect": f"{issuer}/oauth/authorize?response_type=code&client_id=rp-alpha&redirect_uri=http://evil.example/callback&scope=openid%20profile&state=s&nonce=n&code_challenge=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa&code_challenge_method=S256",
    "missing_nonce": f"{issuer}/oauth/authorize?response_type=code&client_id=rp-alpha&redirect_uri={redir}&scope=openid%20profile&state=s&code_challenge=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa&code_challenge_method=S256",
}

lines = []
with httpx.Client(follow_redirects=False, timeout=10) as client:
    client.post(f"{issuer}/login", data={"username": "alice", "password": "PortalDemo!23"})
    for name, url in cases.items():
        response = client.get(url)
        location = response.headers.get("location", "")
        lines.append(f"{name} status={response.status_code} location={location} body={response.text[:180]!r}")

out = Path(__file__).resolve().parents[1] / "evidence" / "oidc-negative.txt"
out.write_text("\n".join(lines), encoding="utf-8")
print("\n".join(lines))
