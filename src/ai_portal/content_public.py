"""Public typed-page overlay. Drafts never appear; CMS remains the fallback."""

from __future__ import annotations

from typing import Any

from .content_import import legacy_mapping
from .content_store import ContentStore

LIST_ROUTES = {
    "/courses": "course",
    "/programs": "program",
    "/faculty": "faculty_role",
}
DETAIL_PREFIXES = (
    ("/courses/", "course"),
    ("/programs/", "program"),
    ("/products/", "product"),
    ("/faculty/", "faculty"),
)
LEGACY_KEEP_CMS = {
    item["oldSlug"]
    for item in legacy_mapping().get("mappings") or []
    if not (len(item.get("newRefs") or []) == 1 and str(item["newRefs"][0]).lower() == item["oldSlug"])
}


def overlay_public_typed(store: ContentStore, site_id: str, locale: str, route: str) -> dict[str, Any] | None:
    if route in LIST_ROUTES:
        entity_type = LIST_ROUTES[route]
        items = store.published_bindings(site_id, locale, entity_type=entity_type)
        if entity_type == "faculty_role":
            items = items + store.published_bindings(site_id, locale, entity_type="faculty_profile")
        if not items:
            return None
        return _list_payload(route, entity_type, items)
    for prefix, kind in DETAIL_PREFIXES:
        if not route.startswith(prefix):
            continue
        slug = route[len(prefix) :]
        if not slug or "/" in slug:
            return None
        if kind == "course" and slug in LEGACY_KEEP_CMS:
            return None
        if kind == "faculty":
            item = store.published_by_slug(site_id, locale, slug)
            if not item or item["type"] not in {"faculty_role", "faculty_profile"}:
                return None
            return _detail_payload(route, item)
        expected = {"course": "course", "program": "program", "product": "product"}[kind]
        item = store.published_by_slug(site_id, locale, slug)
        if not item or item["type"] != expected:
            return None
        if kind == "program":
            item = _with_program_courses(store, site_id, locale, item)
        return _detail_payload(route, item)
    return None


def resolve_content_ref(store: ContentStore, site_id: str, locale: str, block: dict[str, Any]) -> dict[str, Any] | None:
    entity_id = str(block.get("entityId") or "")
    revision = block.get("revision")
    if not entity_id or not isinstance(revision, int):
        return None
    entity = store.get_entity(entity_id)
    if not entity:
        return None
    binding = store.get_binding(site_id, entity_id, locale)
    if not binding or binding["published_pointer"] is None:
        return None
    if int(binding["published_pointer"]) != int(revision) or int(binding["pinned_revision"]) != int(revision):
        return None
    row = {
        "entity_id": entity_id,
        "published_pointer": binding["published_pointer"],
        "approved_override": binding["approved_override"],
        "slug": binding["slug"],
        "entity_type": entity["entity_type"],
        "availability": entity["availability"],
    }
    # public_from_binding expects sqlite3.Row-like mapping
    item = store.public_from_binding(_BindingView(row))
    if not item:
        return None
    return item


class _BindingView(dict):
    def __getitem__(self, key):
        return dict.__getitem__(self, key)


def apply_content_refs(store: ContentStore, site_id: str, locale: str, blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    resolved: list[dict[str, Any]] = []
    for block in blocks:
        if block.get("type") != "content_ref":
            resolved.append(block)
            continue
        item = resolve_content_ref(store, site_id, locale, block)
        if not item:
            continue
        resolved.append({**block, "resolved": item})
    return resolved


def typed_sitemap_routes(store: ContentStore, site_id: str, locale: str) -> list[str]:
    routes: list[str] = []
    courses = store.published_bindings(site_id, locale, entity_type="course")
    programs = store.published_bindings(site_id, locale, entity_type="program")
    products = store.published_bindings(site_id, locale, entity_type="product")
    faculty = store.published_bindings(site_id, locale, entity_type="faculty_role") + store.published_bindings(
        site_id, locale, entity_type="faculty_profile"
    )
    if courses:
        routes.append("/courses")
        routes.extend(f"/courses/{item['slug']}" for item in courses if item["slug"] not in LEGACY_KEEP_CMS)
    if programs:
        routes.append("/programs")
        routes.extend(f"/programs/{item['slug']}" for item in programs)
    routes.extend(f"/products/{item['slug']}" for item in products)
    if faculty:
        routes.append("/faculty")
        routes.extend(f"/faculty/{item['slug']}" for item in faculty)
    return routes


def _with_program_courses(store: ContentStore, site_id: str, locale: str, item: dict[str, Any]) -> dict[str, Any]:
    courses = {entry["payload"]["id"]: entry for entry in store.published_bindings(site_id, locale, entity_type="course")}
    linked = []
    for course_id in item["payload"].get("courseRefs") or []:
        course = courses.get(course_id)
        if course:
            linked.append({"id": course_id, "slug": course["slug"], "title": course["payload"]["title"], "hours": course["payload"]["hours"]})
        else:
            linked.append({"id": course_id, "slug": None, "title": course_id, "hours": None, "unpublished": True})
    payload = dict(item)
    payload["courses"] = linked
    return payload


def _list_payload(route: str, entity_type: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    titles = {
        "/courses": ("课程目录", "按方向、学时和先修浏览已发布课程。未映射真实开班信息时仅提供咨询。"),
        "/programs": ("培养方案", "培养方案引用共享课程版本。PR-22 为可选专题集合。"),
        "/faculty": ("师资与导师角色", "当前仅展示已审核角色。真实姓名与头像须另行授权；未确认前显示师资安排待确认。"),
    }
    title, description = titles[route]
    public_items = [_public_card(item) for item in items]
    blocks = [
        {"id": "typed-hero", "type": "hero", "title": title, "body": description, "variant": "split", "actions": [{"label": "咨询安排", "href": "/contact"}]},
        {
            "id": "typed-list",
            "type": "course_catalog" if entity_type == "course" else "cards",
            "title": title,
            "variant": "directory",
            "items": [
                {
                    "title": card["title"],
                    "body": card["summary"],
                    "href": card["href"],
                    "category": card.get("category") or "",
                    "status": card.get("availability") or "planned",
                }
                for card in public_items
            ],
        },
    ]
    return {
        "seo": {"title": title, "description": description},
        "blocks": blocks,
        "typed": {"kind": f"{entity_type}_list" if entity_type != "faculty_role" else "faculty_list", "items": public_items},
    }


def _detail_payload(route: str, item: dict[str, Any]) -> dict[str, Any]:
    payload = item["payload"]
    title = payload.get("title") or payload.get("name") or payload.get("publicDisplayName") or item["slug"]
    description = payload.get("description") or payload.get("summary") or payload.get("expertise") or payload.get("approvedBio") or title
    enroll_open = bool(payload.get("sourceCourseId")) and item.get("availability") == "available"
    typed = {
        "kind": item["type"],
        "item": {
            **_public_card(item),
            "payload": payload,
            "revision": item["revision"],
            "availability": item.get("availability") or "planned",
            "enrollOpen": enroll_open,
            "consultOnly": not enroll_open,
            "courses": item.get("courses") or [],
            "facultyPending": item["type"] in {"faculty_role", "course", "program"} and not payload.get("teacherRefs") and not payload.get("publicDisplayName"),
        },
    }
    blocks = [
        {"id": "typed-hero", "type": "hero", "title": title[:160], "body": str(description)[:1200], "variant": "split", "actions": [{"label": "咨询课程或方案", "href": "/contact"}]},
        {"id": "typed-cta", "type": "cta", "title": "开班与费用以授权源为准", "body": "未完成真实课程映射或权益核验时，本页只提供咨询，不展示虚构班期或价格。", "href": "/contact", "label": "提交咨询"},
    ]
    if item["type"] == "course":
        blocks.insert(
            1,
            {
                "id": "typed-modules",
                "type": "timeline",
                "title": "课程大纲",
                "items": [{"title": f"{module['title']} · {module['hours']}学时", "body": module["summary"]} for module in payload.get("modules") or []],
            },
        )
    return {"seo": {"title": str(title)[:120], "description": str(description)[:300]}, "blocks": blocks, "typed": typed}


def _public_card(item: dict[str, Any]) -> dict[str, Any]:
    payload = item["payload"]
    entity_type = item["type"]
    slug = item["slug"]
    href = {
        "course": f"/courses/{slug}",
        "program": f"/programs/{slug}",
        "product": f"/products/{slug}",
        "faculty_role": f"/faculty/{slug}",
        "faculty_profile": f"/faculty/{slug}",
        "project_template": f"/programs/{slug}",
    }.get(entity_type, f"/{slug}")
    title = payload.get("title") or payload.get("name") or payload.get("publicDisplayName") or slug
    summary = payload.get("description") or payload.get("summary") or payload.get("expertise") or payload.get("approvedBio") or payload.get("outcome") or ""
    category = payload.get("direction") or payload.get("kind") or entity_type
    return {
        "entityId": item["entityId"],
        "type": entity_type,
        "slug": slug,
        "href": href,
        "title": title,
        "summary": summary,
        "hours": payload.get("hours"),
        "audience": payload.get("audience"),
        "category": category,
        "availability": item.get("availability") or "planned",
        "aiLabeled": bool(payload.get("aiLabeled")),
        "courseSelection": payload.get("courseSelection"),
    }
