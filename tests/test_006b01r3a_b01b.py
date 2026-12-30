"""Product regression: install in repository tests/ with the source patch."""
from dataclasses import replace
import json
from contextlib import closing
import pytest
from fastapi.testclient import TestClient

from ai_portal.activation_request import ActivationRequestError, MAX_BODY_BYTES, decode_activation_request
from ai_portal.db import connect
from ai_portal.portal_app import ADMIN_COOKIE
from ai_portal.unified_activation import ActivationError, review_candidate, activate_candidate, R3_ISOLATION_MARKER
from tests.helpers import bind_session, csrf_token
from tests.test_006b01r3_activation import _setup_target, _prepare, _review, SITE, LOCALE, ADMIN_HOST

@pytest.mark.parametrize("raw", [
    b'[]', b'null', b'{', b'{"runId":"r"}',
    b'{"runId":"r","expectedGeneration":true}',
    b'{"runId":"r","expectedGeneration":"0"}',
    b'{"runId":"r","expectedGeneration":0.0}',
    b'{"runId":"r","expectedGeneration":-1}',
    b'{"runId":"r","expectedGeneration":9223372036854775807}',
    b'{"runId":"r","expectedGeneration":0,"expectedGeneration":1}',
    b'{"runId":"r","expectedGeneration":NaN}',
    b'{"runId":"r","expectedGeneration":0,"tenantId":"forged"}',
    b'{"runId":"r","expectedGeneration":0,"locale":null}',
    b'{"runId":"r","expectedGeneration":0,"redirects":[{"from":true,"to":"/"}]}',
    b'{"runId":"r","expectedGeneration":0,"redirects":[{"from":"/","to":"/a","extra":1}]}',
])
def test_activation_request_contract_rejects_malformed(raw):
    with pytest.raises(ActivationRequestError) as err:
        decode_activation_request("prepare", raw)
    assert err.value.status == 422

def test_activation_http_request_limits_and_cross_site_candidate(tmp_path, monkeypatch, settings):
    _,target,_,applied=_setup_target(tmp_path,monkeypatch,add_domains=True)
    settings2=replace(settings,data_dir=target.parent,demo_seed=False)
    app,session_id,_,_=bind_session(settings2,"platformadmin",host=ADMIN_HOST,surface="admin")
    client=TestClient(app,base_url=f"http://{ADMIN_HOST}")
    cookies={ADMIN_COOKIE:session_id}
    headers={"X-CSRF-Token":csrf_token(app,session_id)}
    base=f"/api/admin/sites/{SITE}/activation"
    valid={"runId":applied["runId"],"expectedGeneration":0,"locale":LOCALE}
    assert client.post(base+"/prepare",cookies=cookies,json=valid).status_code==403
    for body in ([1],None,{**valid,"expectedGeneration":True},{**valid,"actor":"forged"},{**valid,"expectedGeneration":"0"}):
        response=client.post(base+"/prepare",cookies=cookies,headers={**headers,"Content-Type":"application/json"},content=json.dumps(body))
        assert response.status_code==422, response.text
        assert response.json()["detail"]=="invalid_activation_request"
    assert client.post(base+"/prepare",cookies=cookies,headers={**headers,"Content-Type":"text/plain"},content="{}").status_code==415
    assert client.post(base+"/prepare",cookies=cookies,headers={**headers,"Content-Type":"application/json"},content=b"x"*(MAX_BODY_BYTES+1)).status_code==413
    assert client.get(base,params={"locale":"unknown"},cookies=cookies).status_code==422
    with closing(connect(target)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM site_activation_candidates").fetchone()[0]==0
    response=client.post(base+"/prepare",cookies=cookies,headers=headers,json=valid)
    assert response.status_code==200,response.text
    candidate=response.json()
    body={"candidateId":candidate["candidateId"],"digest":candidate["digest"]}
    for ttl in (0,-1,7201,True,"3600"):
        response=client.post(base+"/review",cookies=cookies,headers=headers,json={**body,"expiresSeconds":ttl})
        assert response.status_code==422,response.text
    assert client.post(base+"/review",cookies=cookies,headers=headers,json=body).status_code==403
    approval=_review(target,candidate["candidateId"],candidate["digest"],tmp_path)
    with closing(connect(target)) as conn:
        conn.execute("INSERT INTO sites(site_id,tenant_id,slug,status,locale,theme,organization_id) VALUES ('other-site','other-tenant','other-site','active',?,'education','other-org')",(LOCALE,))
        conn.commit()
    other="/api/admin/sites/other-site/activation"
    assert client.post(other+"/review",cookies=cookies,headers=headers,json=body).status_code==404
    activate={**body,"approvalRef":approval["approvalRef"],"idempotencyKey":"contract-test","expectedGeneration":0}
    assert client.post(other+"/activate",cookies=cookies,headers=headers,json=activate).status_code==404
    with closing(connect(target)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM site_activations").fetchone()[0]==0
        assert conn.execute("SELECT COUNT(*) FROM site_activation_approvals").fetchone()[0]==1

def test_service_authority_rechecked_within_transaction(tmp_path, monkeypatch):
    _,target,_,_=_setup_target(tmp_path,monkeypatch)
    candidate=_prepare(target,tmp_path)
    kwargs={"allowed_root":tmp_path,"isolation_marker":R3_ISOLATION_MARKER,"app_env":"test"}
    with closing(connect(target)) as conn:
        row=conn.execute("SELECT * FROM sites WHERE site_id=?",(SITE,)).fetchone()
        authority=(SITE,row["tenant_id"],row["organization_id"])
    wrong=(SITE,authority[1],"other-org")
    with pytest.raises(ActivationError) as err:
        review_candidate(target,candidate_id=candidate["candidateId"],digest=candidate["digest"],actor="fixture-reviewer",can_review=True,expected_authority=wrong,**kwargs)
    assert err.value.status_code==404
    approval=_review(target,candidate["candidateId"],candidate["digest"],tmp_path)
    # Change authoritative site ownership after the route-level authorization tuple was resolved.
    with closing(connect(target)) as conn:
        conn.execute("UPDATE sites SET organization_id='changed-org' WHERE site_id=?",(SITE,))
        conn.commit()
    with pytest.raises(ActivationError) as err:
        activate_candidate(target,candidate_id=candidate["candidateId"],digest=candidate["digest"],approval_ref=approval["approvalRef"],expected_generation=0,idempotency_key="authority-test",actor="fixture-admin",can_activate=True,expected_authority=authority,**kwargs)
    assert err.value.status_code==404
    with closing(connect(target)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM site_activations").fetchone()[0]==0
