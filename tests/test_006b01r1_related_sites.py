from __future__ import annotations

from fastapi.testclient import TestClient

from ai_portal.portal_app import SESSION_COOKIE
from tests.helpers import bind_session
from tests.test_005 import _admin
from tests.test_005r2 import _create_approved, _post


def test_006b01r1_product_related_sites_filtered_and_readonly_template_unresolved_hidden(settings):
    app, sid, client, csrf = _admin(settings, "platformadmin")
    product_payload = {
        "id": "P-R1-SITE", "slug": "p-r1-site", "name": "站点过滤产品", "summary": "测试产品摘要",
        "features": [{"text": "规划能力", "claimState": "planned"}],
        "relatedSiteIds": ["education", "lab", "corporate"],
    }
    product_id = _create_approved(client, sid, csrf, "corporate", "product", product_payload, "p-r1-site")
    admin_detail = client.get(f"/api/admin/content/{product_id}", cookies={SESSION_COOKIE: sid})
    assert admin_detail.status_code == 200
    admin_sites = {item["entityId"] for item in admin_detail.json()["related"] if item.get("type") == "site"}
    assert admin_sites == {"education", "lab", "corporate"}

    # Editor role only has corporate (org-a) site access in demo fixtures; education/lab site links must be hidden.
    ed_app, editor, _row, _sid = bind_session(settings, "editor")
    ed_client = TestClient(ed_app)
    ed_detail = ed_client.get(f"/api/admin/content/{product_id}", cookies={SESSION_COOKIE: editor})
    assert ed_detail.status_code == 200, ed_detail.text
    ed_sites = {item["entityId"] for item in ed_detail.json()["related"] if item.get("type") == "site"}
    assert ed_sites == {"corporate"}

    # Platform template with an unresolved reference: platform admin (source editor) sees it; org editor read-only does not.
    template_program = _post(
        client, sid, csrf, "/api/admin/content",
        {
            "siteId": "corporate",
            "type": "program",
            "platformTemplate": True,
            "payload": {
                "id": "PR-TPL-R1", "slug": "pr-tpl-r1", "title": "共享模板方案", "audience": "通用", "hours": 2,
                "courseRefs": ["MISSING-R1"], "courseSelection": "required", "prerequisites": "无", "outcome": "模板成果",
            },
        },
    )
    assert template_program.status_code == 200, template_program.text
    template_id = template_program.json()["entityId"]
    admin_related = client.get(f"/api/admin/content/{template_id}", cookies={SESSION_COOKIE: sid}).json()["related"]
    assert any(item.get("unresolved") and item.get("entityId") == "MISSING-R1" for item in admin_related)
    ed_template = ed_client.get(f"/api/admin/content/{template_id}", cookies={SESSION_COOKIE: editor})
    if ed_template.status_code == 200:
        # The read-only payload contains the authored ref, but related/impact must not expose unresolved raw values.
        assert all(not item.get("unresolved") for item in ed_template.json()["related"])
        assert all(item.get("entityId") != "MISSING-R1" for item in ed_template.json()["related"])
    else:
        assert ed_template.status_code in {403, 404}
