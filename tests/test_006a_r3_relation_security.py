from __future__ import annotations

from ai_portal.content_ids import owner_scope
from ai_portal.content_registry import preview_path
from ai_portal.portal_app import SESSION_COOKIE
from tests.helpers import bind_session, csrf_token
from tests.test_005 import _admin
from tests.test_005r1 import COURSE
from tests.test_005r2 import _create_approved, _post
from fastapi.testclient import TestClient


def _course(pid: str, slug: str, title: str) -> dict:
    return {**COURSE, "id": pid, "slug": slug, "title": title}


def _program(pid: str, slug: str, refs: list[str], title: str = "安全测试方案") -> dict:
    return {
        "id": pid,
        "slug": slug,
        "title": title,
        "audience": "内部",
        "hours": 2,
        "courseRefs": refs,
        "courseSelection": "required",
        "prerequisites": "无",
        "outcome": "完成安全测试",
    }


def _template_course(client, sid: str, csrf: str, *, pid: str, slug: str, title: str) -> str:
    created = _post(
        client, sid, csrf, "/api/admin/content",
        {"siteId": "corporate", "type": "course", "platformTemplate": True, "payload": _course(pid, slug, title)},
    )
    assert created.status_code == 200, created.text
    entity_id = created.json()["entityId"]
    submitted = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/submit", {"expectedEditVersion": created.json()["editVersion"]})
    assert submitted.status_code == 200, submitted.text
    approved = _post(client, sid, csrf, f"/api/admin/content/{entity_id}/approve", {"expectedEditVersion": submitted.json()["editVersion"]})
    assert approved.status_code == 200, approved.text
    return entity_id


def _related(client: TestClient, sid: str, entity_id: str) -> list[dict]:
    response = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid})
    assert response.status_code == 200, response.text
    return response.json()["related"]


def test_006a_r3_relation_security_cross_tenant_entity_and_same_slug_incoming(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    content = app.state.content
    # Same business id GEN-SEC exists in two tenants; program in education must resolve only within education.
    edu_course = _create_approved(client, sid, csrf, "education", "course", _course("GEN-SEC", "edu-sec", "教育租户课程"), "edu-sec")
    corp_course = _create_approved(client, sid, csrf, "corporate", "course", _course("GEN-SEC", "corp-sec", "企业租户课程"), "corp-sec")
    edu_program = _create_approved(
        client, sid, csrf, "education", "program", _program("PR-EDU-SEC", "edu-sec-program", ["GEN-SEC"], "教育租户方案"), "edu-sec-program",
    )
    conn = content.conn
    row = conn.execute(
        "SELECT to_entity_id FROM content_relations WHERE from_entity_id = ? AND relation_type = 'courseRefs' AND to_ref = 'GEN-SEC'",
        (edu_program,),
    ).fetchone()
    assert row is not None and row["to_entity_id"] == edu_course
    # Corporate course must not see education program as an incoming backlink even though the raw ref matches.
    assert all(item["entityId"] != edu_program for item in content.related_entities(corp_course))
    assert any(item["entityId"] == edu_program for item in content.related_entities(edu_course))

    # Direct entity reference from another tenant is not resolved and target title/id is not leaked.
    corp_rule_payload = {
        "id": "RULE-X", "slug": "rule-x", "title": "跨租户引用规则", "version": "rule-x-v1",
        "audience": ["内部"], "goal": "AI", "prerequisites": [],
        "publishedEntityRefs": [{"entityId": edu_course, "revision": 1}], "exclusions": [],
    }
    corp_rule = _create_approved(client, sid, csrf, "corporate", "consult_rule", corp_rule_payload, "rule-x")
    relation = conn.execute(
        "SELECT target_type, to_ref, to_entity_id FROM content_relations WHERE from_entity_id = ? AND relation_type = 'publishedEntityRefs'",
        (corp_rule,),
    ).fetchone()
    assert relation is not None and relation["target_type"] == "entity"
    assert relation["to_ref"] == edu_course and relation["to_entity_id"] is None
    rule_related = _related(client, sid, corp_rule)
    assert not any(item["entityId"] == edu_course and not item.get("unresolved") for item in rule_related)
    assert all("教育租户课程" not in str(item.get("title")) for item in rule_related)

    # Same slug/id across orgs: lab program backlink is hidden from corporate-scope viewer and vice versa.
    corp_shared = _create_approved(client, sid, csrf, "corporate", "course", _course("GEN-ORG", "same-slug", "企业组织课程"), "same-slug")
    lab_shared = _create_approved(client, sid, csrf, "lab", "course", _course("GEN-ORG", "same-slug", "实验室组织课程"), "same-slug")
    lab_program = _create_approved(client, sid, csrf, "lab", "program", _program("PR-LAB-SEC", "lab-sec-program", ["GEN-ORG"], "实验室组织方案"), "lab-sec-program")
    lab_rows = [
        row["to_entity_id"]
        for row in conn.execute(
            "SELECT to_entity_id FROM content_relations WHERE from_entity_id = ? AND relation_type = 'courseRefs'", (lab_program,)
        )
    ]
    assert lab_rows == [lab_shared]
    assert all(item["entityId"] != lab_program for item in content.related_entities(corp_shared))
    org_a = {owner_scope("demo-tenant-a", "org-a")}
    assert all(item["entityId"] != lab_program for item in content.related_entities(lab_shared, allowed_owner_scopes=org_a))
    assert any(item["entityId"] == lab_program for item in content.related_entities(lab_shared, allowed_owner_scopes=None))


def test_006a_r3_relation_security_platform_template_ambiguity_and_rebuild(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    content = app.state.content
    # Platform template referenced by two orgs: backlinks respect viewer owner scopes.
    template = _template_course(client, sid, csrf, pid="TPL-1", slug="tpl-1", title="平台模板课程")
    corp_program = _create_approved(client, sid, csrf, "corporate", "program", _program("PR-TPL-C", "tpl-corp", ["TPL-1"], "企业模板方案"), "tpl-corp")
    lab_program = _create_approved(client, sid, csrf, "lab", "program", _program("PR-TPL-L", "tpl-lab", ["TPL-1"], "实验室模板方案"), "tpl-lab")
    conn = content.conn
    resolved = conn.execute(
        "SELECT to_entity_id FROM content_relations WHERE from_entity_id = ? AND relation_type = 'courseRefs' AND to_ref = 'TPL-1'",
        (corp_program,),
    ).fetchone()
    assert resolved is not None and resolved["to_entity_id"] == template
    # Both corporate (tenant a org a) and lab (tenant a org a-lab) reference the template; viewer scope filters backlinks.
    visible_corp = content.related_entities(template, allowed_owner_scopes={owner_scope("demo-tenant-a", "org-a")})
    assert {item["entityId"] for item in visible_corp} == {corp_program}
    visible_all = content.related_entities(template, allowed_owner_scopes=None)
    assert {item["entityId"] for item in visible_all} == {corp_program, lab_program}

    # Ambiguous same business id in two platform templates must not resolve randomly.
    tpl_dup_a = _template_course(client, sid, csrf, pid="GEN-DUP", slug="tpl-dup-a", title="重复模板甲")
    _template_course(client, sid, csrf, pid="GEN-DUP", slug="tpl-dup-b", title="重复模板乙")
    dup_program = _create_approved(client, sid, csrf, "corporate", "program", _program("PR-DUP", "dup-program", ["GEN-DUP"], "歧义方案"), "dup-program")
    row = conn.execute(
        "SELECT to_entity_id FROM content_relations WHERE from_entity_id = ? AND relation_type = 'courseRefs' AND to_ref = 'GEN-DUP'",
        (dup_program,),
    ).fetchone()
    assert row is not None and row["to_entity_id"] is None
    assert any(item.get("unresolved") and item["entityId"] == "GEN-DUP" for item in content.related_entities(dup_program))

    # Unresolved reference becomes resolved after target creation + rebuild (rebuildable derived index).
    future_program = _create_approved(client, sid, csrf, "corporate", "program", _program("PR-FUTURE", "future-program", ["GEN-FUTURE"], "未来引用方案"), "future-program")
    before = conn.execute(
        "SELECT to_entity_id FROM content_relations WHERE from_entity_id = ? AND relation_type = 'courseRefs' AND to_ref = 'GEN-FUTURE'",
        (future_program,),
    ).fetchone()
    assert before is not None and before["to_entity_id"] is None
    future_course = _create_approved(client, sid, csrf, "corporate", "course", _course("GEN-FUTURE", "future-course", "未来课程"), "future-course")
    assert content.rebuild_relations() >= 1
    after = conn.execute(
        "SELECT to_entity_id FROM content_relations WHERE from_entity_id = ? AND relation_type = 'courseRefs' AND to_ref = 'GEN-FUTURE'",
        (future_program,),
    ).fetchone()
    assert after is not None and after["to_entity_id"] == future_course
    assert any(item["entityId"] == future_course and item["relation"] == "references:courseRefs" for item in content.related_entities(future_program))

    # Editor of org-a cannot fetch a lab-scoped entity detail (site/entity scope denial) or see its relation data.
    ed_app, editor, _row, _sid = bind_session(settings, "editor")
    ed_client = TestClient(ed_app)
    assert ed_client.get(f"/api/admin/content/{lab_program}", cookies={SESSION_COOKIE: editor}).status_code in {403, 404}
    assert preview_path("consult_rule", "x") == "/contact"
