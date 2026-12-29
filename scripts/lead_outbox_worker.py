"""Operational entrypoint for 006A-R2 lead handoff delivery (gated, default-off).

- Without explicit ``AI_PORTAL_LEAD_HANDOFF_ENABLED=1`` plus base URL + service token,
  or when the source gate is not READY outside test/development, the worker refuses
  with BLOCKED_REAL_SOURCE and sends no network request.
- Production (APP_ENV=production) is always NO_GO.
- When explicitly enabled in an isolated test/development environment it uses
  HttpLeadTransport (LEAD_WIRE_V1), decrypts contact only in this BFF process, and
  prints only processed counts/states (never PII or tokens).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_portal.source_gate import validate_source_gate  # noqa: E402


def _gate_ready() -> bool:
    manifest = json.loads((ROOT / "content" / "006a" / "config" / "source_gate.json").read_text(encoding="utf-8"))
    report = validate_source_gate(manifest)
    aicourse = next((item for item in report["sources"] if item["product"] == "AICourse"), None)
    return bool(aicourse and aicourse["status"] == "READY")


def main() -> int:
    app_env = os.environ.get("APP_ENV", "production").strip().lower()
    if app_env == "production":
        print("NO_GO: production lead worker is disabled; no request sent")
        return 2
    enabled = os.environ.get("AI_PORTAL_LEAD_HANDOFF_ENABLED") == "1"
    base = os.environ.get("AI_PORTAL_LEAD_HANDOFF_BASE", "").strip()
    token = os.environ.get("AI_PORTAL_LEAD_HANDOFF_TOKEN", "").strip()
    if not enabled or not base or not token:
        print("BLOCKED_REAL_SOURCE: AICourse handoff contract is not signed or worker gate is off; no request sent")
        return 2
    if app_env not in {"test", "development"} and not _gate_ready():
        print("BLOCKED_REAL_SOURCE: AICourse source gate is not READY; no request sent")
        return 2
    from ai_portal.crypto import ensure_fernet
    from ai_portal.db import apply_migrations, connect
    from ai_portal.lead_handoff import HttpLeadTransport, process_outbox

    allowed = tuple(item.strip() for item in os.environ.get("AI_PORTAL_LEAD_HANDOFF_ALLOWED_HOSTS", "").split(",") if item.strip())
    try:
        transport = HttpLeadTransport(
            base,
            token,
            audience=os.environ.get("AI_PORTAL_LEAD_HANDOFF_AUDIENCE", "ai-course"),
            timeout_seconds=float(os.environ.get("AI_PORTAL_LEAD_HANDOFF_TIMEOUT_SECONDS", "5")),
            allowed_hosts=allowed,
        )
    except ValueError:
        print("BLOCKED_REAL_SOURCE: lead worker transport configuration invalid; no request sent")
        return 2
    data_dir = Path(os.environ.get("AI_PORTAL_DATA", str(ROOT / "data")))
    conn = connect(data_dir / "portal.sqlite")
    apply_migrations(conn, kind="portal")
    fernet = ensure_fernet(data_dir / "lead.key")

    def contact_resolver(lead):
        try:
            plain = fernet.decrypt(str(lead["contact_encrypted"]).encode("ascii")).decode("utf-8")
        except Exception:
            return None
        if "@" in plain:
            return {"email": plain}
        if plain:
            return {"phone": plain}
        return None

    results = process_outbox(
        conn,
        transport,
        worker_id=os.environ.get("AI_PORTAL_LEAD_WORKER_ID", "portal-worker"),
        contact_resolver=contact_resolver,
    )
    print(json.dumps({"processed": len(results), "states": sorted({str(item.get("state")) for item in results})}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
