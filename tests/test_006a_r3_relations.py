from __future__ import annotations

from ai_portal.portal_app import SESSION_COOKIE
from tests.test_005 import _admin
from tests.test_005r1 import COURSE
from tests.test_005r2 import _create_approved, _post


def _program(course_refs: list[str], *, slug: str = "r3-rel-program", pid: str = "PR-R3") -> dict:
    return {
        "id": pid,
        "slug": slug,
        "title": "R3 合成培养方案",
        "audience": "内部",
        "hours": 2,
        "courseRefs": course_refs,
        "courseSelection": "required",
        "prerequisites": "无",
        "outcome": "完成合成方案",
    }


def test_006a_r3_relations_backlinks_revision_update_and_impact(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    course1 = _create_approved(
        client, sid, csrf, "education", "course",
        {**COURSE, "id": "GEN-101", "slug": "r3-rel-course", "title": "关系测试课程一"}, "r3-rel-course",
    )
    course2 = _create_approved(
        client, sid, csrf, "education", "course",
        {**COURSE, "id": "GEN-102", "slug": "r3-rel-course-2", "title": "关系测试课程二"}, "r3-rel-course-2",
    )
    program_id = _create_approved(client, sid, csrf, "education", "program", _program(["GEN-101"]), "r3-rel-program")

    def related(entity_id: str) -> list[dict]:
        response = client.get(f"/api/admin/content/{entity_id}", cookies={SESSION_COOKIE: sid})
        assert response.status_code == 200, response.text
        return response.json()["related"]

    # Course has incoming backlink from program; program has resolved outgoing link to course.
    course_related = related(course1)
    assert any(item["entityId"] == program_id and item["relation"] == "referencedBy:courseRefs" for item in course_related)
    program_related = related(program_id)
    assert any(item["entityId"] == course1 and item["relation"] == "references:courseRefs" for item in program_related)
    assert related(course2) == []

    # Revision changing courseRefs replaces stale relations.
    detail = client.get(f"/api/admin/content/{program_id}", cookies={SESSION_COOKIE: sid}).json()
    revised = _post(
        client, sid, csrf, f"/api/admin/content/{program_id}/revisions",
        {"expectedEditVersion": detail["editVersion"], "payload": _program(["GEN-102"])},
    )
    assert revised.status_code == 200, revised.text
    assert related(course1) == []
    assert any(item["entityId"] == program_id for item in related(course2))
    program_related = related(program_id)
    assert any(item["entityId"] == course2 and not item.get("unresolved") for item in program_related)
    assert not any(item["entityId"] == course1 for item in program_related)

    # Unresolved references remain visible as impact for editorial repair rather than silently disappearing.
    missing_id = _create_approved(
        client, sid, csrf, "education", "program", _program(["MISSING-1"], slug="r3-rel-missing", pid="PR-MISS"), "r3-rel-missing",
    )
    impact = app.state.content.relation_impact(missing_id)
    assert [item["entityId"] for item in impact["unresolvedOutgoing"]] == ["MISSING-1"]
    assert any(item["entityId"] == "MISSING-1" and item.get("unresolved") for item in related(missing_id))

    # Relation index can be rebuilt from current revisions (derived/cache only).
    conn = app.state.content.conn
    before = conn.execute("SELECT COUNT(*) AS n FROM content_relations").fetchone()["n"]
    assert before >= 2
    conn.execute("DELETE FROM content_relations")
    conn.commit()
    assert app.state.content.rebuild_relations() >= 2
    assert any(item["entityId"] == program_id for item in related(course2))


def test_006a_r3_relations_consult_rule_entity_refs_and_migration_table(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    course_id = _create_approved(
        client, sid, csrf, "education", "course",
        {**COURSE, "id": "GEN-201", "slug": "r3-rel-rule-course", "title": "规则引用课程"}, "r3-rel-rule-course",
    )
    rule_payload = {
        "id": "RULE-REL-1",
        "slug": "r3-rel-rule",
        "title": "关系测试规则",
        "version": "r3-rel-rule-v1",
        "audience": ["内部"],
        "goal": "AI",
        "prerequisites": [],
        "publishedEntityRefs": [{"entityId": course_id, "revision": 1}],
        "exclusions": [],
    }
    rule_id = _create_approved(client, sid, csrf, "education", "consult_rule", rule_payload, "r3-rel-rule")
    row = app.state.content.conn.execute(
        "SELECT relation_type, target_type, to_ref, to_entity_id FROM content_relations WHERE from_entity_id = ? AND relation_type = 'publishedEntityRefs'",
        (rule_id,),
    ).fetchone()
    assert row is not None and row["target_type"] == "entity" and row["to_ref"] == course_id and row["to_entity_id"] == course_id
    response = client.get(f"/api/admin/content/{course_id}", cookies={SESSION_COOKIE: sid})
    assert any(item["entityId"] == rule_id and item["relation"] == "referencedBy:publishedEntityRefs" for item in response.json()["related"])

    # Migration 015 table/index exists on a fresh database.
    tables = {item[0] for item in app.state.content.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "content_relations" in tables
    indexes = {item[1] for item in app.state.content.conn.execute("PRAGMA index_list(content_relations)")}
    assert {"idx_content_relations_target", "idx_content_relations_entity", "idx_content_relations_from"} <= indexes
