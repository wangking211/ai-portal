from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from ai_portal.portal_app import SESSION_COOKIE
from tests.helpers import publish_reviewed
from tests.test_005 import _admin
from tests.test_005r1 import COURSE
from tests.test_005r2 import _binding, _create_approved, _post

ROOT = Path(__file__).resolve().parents[1]


def test_006b01_inventory_counts_digests_and_backup_restore(tmp_path, settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    entity_id = _create_approved(client, sid, csrf, "education", "course", {**COURSE, "id": "INV-C1", "slug": "inv-course"}, "inv-course")
    binding = _binding(client, sid, entity_id)
    bound = _post(
        client, sid, csrf, "/api/admin/sites/education/content/bind",
        {"entityId": entity_id, "pinnedRevision": 1, "slug": "inv-course", "locale": "zh-CN", "expectedVersion": binding["edit_version"]},
    )
    assert bound.status_code == 200
    assert publish_reviewed(client, sid, csrf, "education", entity_id).status_code == 200
    out = tmp_path / "inventory.json"
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/content_inventory.py"), "--db", str(settings.portal_db), "--out", str(out)],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    inventory = json.loads(out.read_text(encoding="utf-8"))
    assert inventory["counts"]["content_entities"] >= 1
    assert inventory["counts"]["content_site_releases"] >= 1
    assert inventory["contentEntitiesByType"]["course"]["published"] >= 1
    assert inventory["bindingsBySite"]["education"] >= 1
    assert inventory["releasesBySite"]["education"] >= 1
    assert inventory["routeMatrixRows"] == 128
    assert len(inventory["digests"]["contentManifest"]) == len("sha256:") + 64
    # No PII/payload/contact fields in inventory output.
    text = out.read_text(encoding="utf-8")
    for forbidden in ("contact_encrypted", "receipt_token", "contactEncrypted", "咨询合成"):
        assert forbidden not in text

    # SQLite online backup + restore yields identical inventory counts/digests (legacy digest reconciliation primitive).
    backup_path = tmp_path / "portal.backup.sqlite"
    src = sqlite3.connect(settings.portal_db)
    dst = sqlite3.connect(backup_path)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    restored = tmp_path / "portal.restored.sqlite"
    restored.write_bytes(backup_path.read_bytes())
    second = subprocess.run(
        [sys.executable, str(ROOT / "scripts/content_inventory.py"), "--db", str(restored)],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    assert second.returncode == 0, second.stderr
    restored_inventory = json.loads(second.stdout)
    assert restored_inventory["counts"] == inventory["counts"]
    assert restored_inventory["digests"] == inventory["digests"]
    assert restored_inventory["relationIndexRows"] == inventory["relationIndexRows"]
    assert {"contentManifest", "pageRevisions", "relations", "contentRevisions", "releasePointers"} <= set(inventory["digests"])

    # Read-only snapshot does not mutate the database file and ignores uncommitted writer changes.
    main_db_bytes = settings.portal_db.read_bytes()
    writer = sqlite3.connect(settings.portal_db, timeout=5)
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("UPDATE content_site_releases SET slug = 'uncommitted-slug'")
    try:
        locked_run = subprocess.run(
            [sys.executable, str(ROOT / "scripts/content_inventory.py"), "--db", str(settings.portal_db)],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
        )
        assert locked_run.returncode == 0, locked_run.stderr
        locked_inventory = json.loads(locked_run.stdout)
        assert locked_inventory["digests"] == inventory["digests"]
        assert settings.portal_db.read_bytes() == main_db_bytes
    finally:
        writer.rollback()
        writer.close()
    # After a committed writer change the next snapshot digest differs (consistent new snapshot).
    writer = sqlite3.connect(settings.portal_db, timeout=5)
    writer.execute("UPDATE content_site_releases SET slug = 'committed-slug'")
    writer.commit()
    writer.close()
    changed = subprocess.run(
        [sys.executable, str(ROOT / "scripts/content_inventory.py"), "--db", str(settings.portal_db)],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert changed.returncode == 0, changed.stderr
    assert json.loads(changed.stdout)["digests"]["contentManifest"] != inventory["digests"]["contentManifest"]

    # Missing legacy/optional tables are handled without crashing (missing table = zero counts).
    sparse = tmp_path / "sparse.sqlite"
    conn = sqlite3.connect(sparse)
    conn.execute("CREATE TABLE sites (site_id TEXT PRIMARY KEY)")
    conn.commit()
    conn.close()
    sparse_run = subprocess.run(
        [sys.executable, str(ROOT / "scripts/content_inventory.py"), "--db", str(sparse)],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert sparse_run.returncode == 0, sparse_run.stderr
    sparse_inventory = json.loads(sparse_run.stdout)
    assert sparse_inventory["counts"] == {"sites": 0}
    assert sparse_inventory["routeMatrixRows"] == 128
