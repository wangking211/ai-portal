"""Copy into product tests/ after applying patch and migration; actual repository fixture tests."""
import json
import sqlite3
import pytest
from concurrent.futures import ThreadPoolExecutor
from ai_portal.db import connect
from ai_portal.unified_activation import ActivationConflict, read_public_snapshot
from tests.test_006b01r3_activation import (
    _setup_target, _prepare, _review, _activate, SITE, LOCALE,
)

def _approve(target, tmp_path, candidate, actor="reviewer-b"):
    return _review(target, candidate["candidateId"], candidate["digest"], tmp_path, actor=actor)

def _apply(target, tmp_path, candidate, approval, **kw):
    return _activate(target, candidate["candidateId"], candidate["digest"], approval["approvalRef"], tmp_path, **kw)

def test_stale_candidate_cannot_be_rebased_by_client(tmp_path, monkeypatch):
    _, target, _, _ = _setup_target(tmp_path, monkeypatch)
    first = _prepare(target, tmp_path)
    other = _prepare(target, tmp_path, actor="editor-other",
                     redirects=[{"from": "/old-alt", "to": "/training/ai"}])
    assert first["candidateId"] != other["candidateId"]
    a = _approve(target, tmp_path, first)
    b = _approve(target, tmp_path, other)
    _apply(target,tmp_path,first,a,key="first")
    with pytest.raises(ActivationConflict) as err:
        _apply(target,tmp_path,other,b,expected_generation=1,key="stale-rebased")
    assert err.value.code == "stale_generation"
    with connect(target) as conn:
        assert conn.execute("SELECT COUNT(*) FROM site_activations").fetchone()[0] == 1

def test_expiry_renewal_preserves_history_and_idempotency(tmp_path, monkeypatch):
    _, target, _, _ = _setup_target(tmp_path, monkeypatch)
    candidate = _prepare(target,tmp_path)
    a = _approve(target,tmp_path,candidate)
    with connect(target) as conn:
        conn.execute("UPDATE site_activation_approvals SET expires_at='2000-01-01T00:00:00Z' WHERE approval_id=?",(a["approvalRef"],))
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(_approve,target,tmp_path,candidate,actor) for actor in ("reviewer-d","reviewer-e")]
        results=[f.result() for f in futures]
    assert results[0]["approvalRef"]==results[1]["approvalRef"]!=a["approvalRef"]
    with connect(target) as conn:
        assert conn.execute("SELECT COUNT(*) FROM site_activation_approvals WHERE candidate_id=?",(candidate["candidateId"],)).fetchone()[0]==2
    with pytest.raises(ActivationConflict) as err:
        _apply(target,tmp_path,candidate,a,key="old")
    assert err.value.code=="approval_expired"
    b=results[0]
    activated=_apply(target,tmp_path,candidate,b,key="renewed")
    replay=_apply(target,tmp_path,candidate,b,key="renewed")
    assert replay["activationId"]==activated["activationId"] and replay["unchanged"]
    with pytest.raises(ActivationConflict) as err:
        _apply(target,tmp_path,candidate,a,key="renewed")
    assert err.value.code=="idempotency_conflict"
    with pytest.raises(ActivationConflict) as err:
        _apply(target,tmp_path,candidate,b,key="renewed",actor="admin-other")
    assert err.value.code=="idempotency_conflict"

def test_prepare_activation_drift_and_historical_read_are_separate(tmp_path, monkeypatch):
    _,target,_,_=_setup_target(tmp_path,monkeypatch)
    candidate=_prepare(target,tmp_path);approval=_approve(target,tmp_path,candidate)
    with connect(target) as conn:
        # Modify a source snapshot row without changing target unified revisions.
        row=conn.execute("SELECT rowid,seo FROM page_revisions WHERE site_id=? LIMIT 1",(SITE,)).fetchone()
        assert row
        original=row["seo"]
        value=json.loads(original or "{}");value["title"]="updated legacy fixture"
        conn.execute("UPDATE page_revisions SET seo=? WHERE rowid=?",(json.dumps(value),row["rowid"]))
    with pytest.raises(ActivationConflict) as err:
        _apply(target,tmp_path,candidate,approval,key="drift")
    assert err.value.code=="source_drift"
    with connect(target) as conn:
        assert conn.execute("SELECT COUNT(*) FROM site_activations").fetchone()[0]==0
        conn.execute("UPDATE page_revisions SET seo=? WHERE rowid=?",(original,row["rowid"]))
    _apply(target,tmp_path,candidate,approval,key="clean")
    with connect(target) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="legacy_writer_disabled_in_unified_mode"):
            conn.execute("UPDATE page_revisions SET seo=? WHERE rowid=?",(json.dumps(value),row["rowid"]))
        assert conn.execute("SELECT seo FROM page_revisions WHERE rowid=?", (row["rowid"],)).fetchone()[0] == original
    with connect(target) as conn:
        assert read_public_snapshot(conn,SITE,LOCALE,app_env="test")["generation"]==1
