"""Public typed-page overlay. Drafts never appear; CMS remains the fallback."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .content_authz import public_payload
from .content_import import legacy_mapping
from .content_store import ContentStore

LIST_ROUTES = {
    "/courses": "course",
    "/programs": "program",
    "/products": "product",
    "/projects": "project_template",
    "/faculty": "faculty_role",
    "/faq": "faq",
    "/articles": "article",
    "/services": "service_offer",
    "/cases": "case_study",
    "/insights": "insight",
}
DETAIL_PREFIXES = (
    ("/courses/", "course"),
    ("/programs/", "program"),
    ("/products/", "product"),
    ("/projects/", "project_template"),
    ("/faculty/", "faculty"),
    ("/faq/", "faq"),
    ("/articles/", "article"),
    ("/services/", "service_offer"),
    ("/cases/", "case_study"),
    ("/insights/", "insight"),
)


def faq_visible(item: dict[str, Any], *, now: datetime | None = None) -> bool:
    payload = item.get("payload") or {}
    if payload.get("reviewStatus") == "retired":
        return False
    try:
        approved = datetime.fromisoformat(str(payload.get("approvedAt") or "").replace("Z", "+00:00"))
        expiry = datetime.fromisoformat(str(payload.get("expiry") or "").replace("Z", "+00:00"))
    except ValueError:
        return False
    stamp = now or datetime.now(timezone.utc)
    if approved.tzinfo is None:
        approved = approved.replace(tzinfo=timezone.utc)
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    return approved <= stamp < expiry
LEGACY_KEEP_CMS = {
    item["oldSlug"]
    for item in legacy_mapping().get("mappings") or []
    if not (len(item.get("newRefs") or []) == 1 and str(item["newRefs"][0]).lower() == item["oldSlug"])
}


def overlay_public_typed(store: ContentStore, site_id: str, locale: str, route: str) -> dict[str, Any] | None:
    if route in LIST_ROUTES:
        entity_type = LIST_ROUTES[route]
        items = store.published_bindings(site_id, locale, entity_type=entity_type)
        if entity_type == "faq":
            items = [item for item in items if faq_visible(item)]
        if entity_type == "article":
            items = [resolved for resolved in (resolve_article_item(store, site_id, locale, item) for item in items) if resolved is not None]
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
        expected = {"course": "course", "program": "program", "product": "product", "project_template": "project_template", "faq": "faq", "article": "article", "service_offer": "service_offer", "case_study": "case_study", "insight": "insight"}[kind]
        item = store.published_by_slug(site_id, locale, slug)
        if not item or item["type"] != expected:
            return None
        if kind == "faq" and not faq_visible(item):
            return None
        if kind == "program":
            item = _with_program_courses(store, site_id, locale, item)
        if kind == "article":
            item = resolve_article_item(store, site_id, locale, item)
            if item is None:
                return None
        return _detail_payload(route, item)
    return None


def _resolve_legacy_article_blocks(store: ContentStore, site_id: str, locale: str, blocks: list[Any]) -> list[dict[str, Any]]:
    """Historical NULL-manifest compatibility only: live published resolution of refs."""
    resolved_blocks: list[dict[str, Any]] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("kind") != "content_ref":
            resolved_blocks.append(block)
            continue
        data = block.get("data") if isinstance(block.get("data"), dict) else {}
        expected_kind = str(data.get("expectedKind") or "")
        ref_locale = str(data.get("locale") or "")
        target = store.resolve_for_site(site_id, str(data.get("entityId") or ""))
        if not target or target["entity_type"] != expected_kind or ref_locale != locale:
            continue
        published = store.published_bindings(site_id, locale, entity_type=expected_kind)
        found = next((entry for entry in published if entry["entityId"] == target["entity_id"]), None)
        if not found:
            continue
        card = _public_card(found)
        resolved_blocks.append(
            {
                "id": block.get("id"),
                "kind": "content_ref",
                "data": {
                    **data,
                    "resolved": {
                        "entityId": found["entityId"],
                        "type": found["type"],
                        "slug": found["slug"],
                        "title": card["title"],
                        "href": card["href"],
                    },
                },
            }
        )
    return resolved_blocks


def resolve_article_item(store: ContentStore, site_id: str, locale: str, item: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve article blocks using the typed release manifest.

    INVALID/MISSING manifests fail closed (hide article); LEGACY_NULL uses explicit historical
    live resolution; VALID uses pinned exact releases plus current authorization checks and
    explicit allowlisted live_query blocks (current site/locale, published only, bounded limit).
    Graph depth/cycle/expansion limits are enforced on read as well as publish.
    """
    if item.get("type") != "article":
        return item
    payload = dict(item.get("payload") or {})
    blocks = payload.get("blocks") if isinstance(payload.get("blocks"), list) else []
    release_id = str(item.get("releaseId") or "")
    status = store.release_dependency_manifest(release_id) if release_id else {"state": "MISSING", "manifest": None, "reason": "release missing"}
    state = status["state"]
    if state in {"INVALID", "MISSING"}:
        return None
    if not store.article_graph_valid(site_id, locale, str(item.get("entityId") or ""), payload):
        return None
    if state == "LEGACY_NULL":
        payload["blocks"] = _resolve_legacy_article_blocks(store, site_id, locale, blocks)
        return {**item, "payload": payload}
    manifest = status["manifest"]
    if not isinstance(manifest, dict):
        return None
    pinned_by_block = {
        str(entry.get("blockId")): entry
        for entry in manifest.get("pinned") or []
        if isinstance(entry, dict)
    }
    live_by_block = {
        str(entry.get("blockId")): entry
        for entry in manifest.get("liveQueries") or []
        if isinstance(entry, dict)
    }
    resolved_blocks: list[dict[str, Any]] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        block_id = str(block.get("id") or "")
        if block.get("kind") == "content_ref":
            data = block.get("data") if isinstance(block.get("data"), dict) else {}
            expected_kind = str(data.get("expectedKind") or "")
            ref_locale = str(data.get("locale") or "")
            pinned = pinned_by_block.get(block_id)
            if not pinned or not pinned.get("resolved"):
                continue
            if (
                pinned.get("entityId") != str(data.get("entityId") or "")
                or pinned.get("kind") != expected_kind
                or pinned.get("locale") != locale
                or ref_locale != locale
            ):
                continue
            target = store.resolve_for_site(site_id, str(pinned.get("targetEntityId") or ""))
            if not target or target["entity_type"] != expected_kind or target["entity_id"] != pinned.get("targetEntityId"):
                continue
            published = store.published_bindings(site_id, locale, entity_type=expected_kind)
            found = next(
                (
                    entry
                    for entry in published
                    if entry["entityId"] == target["entity_id"]
                    and entry.get("releaseId") == pinned.get("releaseId")
                    and int(entry.get("revision") or 0) == int(pinned.get("revision") or 0)
                ),
                None,
            )
            if not found:
                continue
            card = _public_card(found)
            resolved_blocks.append(
                {
                    "id": block.get("id"),
                    "kind": "content_ref",
                    "data": {
                        **data,
                        "resolved": {
                            "entityId": found["entityId"],
                            "type": found["type"],
                            "slug": found["slug"],
                            "title": card["title"],
                            "href": card["href"],
                        },
                    },
                }
            )
            continue
        if block.get("kind") == "live_query":
            live = live_by_block.get(block_id)
            if not live:
                continue
            allowed_kind = str(live.get("allowedKind") or "")
            limit = live.get("limit")
            if allowed_kind not in {"course", "product", "program"} or type(limit) is not int or not (1 <= limit <= 12):
                continue
            # Explicit live list policy: current site/locale only, authorized published releases only, bounded limit.
            live_items = store.published_bindings(site_id, locale, entity_type=allowed_kind)[:limit]
            resolved_blocks.append(
                {
                    "id": block.get("id"),
                    "kind": "live_query",
                    "data": {
                        "allowedKind": allowed_kind,
                        "limit": limit,
                        "items": [_public_card(entry) for entry in live_items],
                    },
                }
            )
            continue
        resolved_blocks.append(block)
    payload["blocks"] = resolved_blocks
    return {**item, "payload": payload}


def resolve_content_ref(store: ContentStore, site_id: str, locale: str, block: dict[str, Any]) -> dict[str, Any] | None:
    entity_id = str(block.get("entityId") or "")
    revision = block.get("revision")
    release_id = block.get("releaseId")
    if not entity_id:
        return None
    entity = store.resolve_for_site(site_id, entity_id)
    if not entity:
        return None
    pointer = store.get_pointer(site_id, entity["entity_id"], locale)
    if not pointer or not pointer["current_release_id"]:
        return None
    release = store.get_release(pointer["current_release_id"])
    if not release or int(release["revoked"]) or not int(release["visible"]):
        return None
    if release_id and release_id not in {release["release_id"], pointer["current_release_id"]}:
        # Stale pin: keep serving the published release for the original revision only when revision still matches.
        if not isinstance(revision, int) or int(release["entity_revision"]) != int(revision):
            return None
    if isinstance(revision, int) and int(release["entity_revision"]) != int(revision) and not release_id:
        # Pointer moved after the CMS pin. Do not silently swap; hide until editor repairs.
        return None
    if isinstance(revision, int) and int(release["entity_revision"]) != int(revision):
        return None
    item = store.published_by_slug(site_id, locale, release["slug"])
    if not item or item["entityId"] != entity["entity_id"]:
        return None
    return item


def apply_content_refs(store: ContentStore, site_id: str, locale: str, blocks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    resolved: list[dict[str, Any]] = []
    saw_ref = False
    for block in blocks:
        if block.get("type") != "content_ref":
            resolved.append(block)
            continue
        saw_ref = True
        item = resolve_content_ref(store, site_id, locale, block)
        if not item:
            resolved.append({**block, "unresolved": True, "repair": "引用的发布版本已变化或不可公开，请编辑修复"})
            continue
        resolved.append({**block, "resolved": item})
    return resolved, saw_ref


def typed_sitemap_routes(store: ContentStore, site_id: str, locale: str) -> list[str]:
    routes: list[str] = []
    courses = store.published_bindings(site_id, locale, entity_type="course")
    programs = store.published_bindings(site_id, locale, entity_type="program")
    products = store.published_bindings(site_id, locale, entity_type="product")
    projects = store.published_bindings(site_id, locale, entity_type="project_template")
    faculty = store.published_bindings(site_id, locale, entity_type="faculty_role") + store.published_bindings(
        site_id, locale, entity_type="faculty_profile"
    )
    if courses:
        routes.append("/courses")
        routes.extend(f"/courses/{item['slug']}" for item in courses if item["slug"] not in LEGACY_KEEP_CMS)
    if programs:
        routes.append("/programs")
        routes.extend(f"/programs/{item['slug']}" for item in programs)
    if products:
        routes.append("/products")
        routes.extend(f"/products/{item['slug']}" for item in products)
    if projects:
        routes.append("/projects")
        routes.extend(f"/projects/{item['slug']}" for item in projects)
    if faculty:
        routes.append("/faculty")
        routes.extend(f"/faculty/{item['slug']}" for item in faculty)
    faqs = [item for item in store.published_bindings(site_id, locale, entity_type="faq") if faq_visible(item)]
    if faqs:
        routes.append("/faq")
        routes.extend(f"/faq/{item['slug']}" for item in faqs)
    articles = store.published_bindings(site_id, locale, entity_type="article")
    if articles:
        routes.append("/articles")
        routes.extend(f"/articles/{item['slug']}" for item in articles)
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
        "/products": ("产品目录", "仅展示已发布产品介绍。未核验能力保持规划状态，入口以咨询为准。"),
        "/projects": ("项目模板", "项目模板描述任务与量规，不是学员成果或作品。"),
        "/faculty": ("师资与导师角色", "当前仅展示已审核角色。真实姓名与头像须另行授权；未确认前显示师资安排待确认。"),
        "/faq": ("常见问题", "仅展示已审核、未过期且带来源引用的品牌/教育 FAQ。"),
        "/articles": ("文章", "统一内容模型发布的文章与专题内容。"),
        "/services": ("服务目录", "仅展示已审核发布的服务内容与交付说明；价格、订单、支付与权益以官方权威模块为准。"),
        "/cases": ("客户案例", "仅展示经客户授权确认并审核发布的案例；未授权案例不会出现在此页面或公开接口。"),
        "/insights": ("新闻与洞察", "知习行发布的实践方法、行业观察与公司动态；仅展示已审核发布的内容。"),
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
    kind = {
        "course": "course_list",
        "program": "program_list",
        "product": "product_list",
        "project_template": "project_list",
        "faculty_role": "faculty_list",
        "faq": "faq_list",
        "article": "article_list",
        "service_offer": "service_offer_list",
        "case_study": "case_study_list",
        "insight": "insight_list",
    }[entity_type]
    return {
        "seo": {"title": title, "description": description},
        "blocks": blocks,
        "typed": {"kind": kind, "items": public_items},
    }


def _detail_payload(route: str, item: dict[str, Any]) -> dict[str, Any]:
    payload = public_payload(item["type"], item["payload"])
    title = payload.get("title") or payload.get("name") or payload.get("publicDisplayName") or payload.get("question") or item["slug"]
    description = payload.get("description") or payload.get("summary") or payload.get("expertise") or payload.get("approvedBio") or payload.get("brief") or payload.get("approvedAnswer") or title
    enroll_open = False
    typed = {
        "kind": item["type"],
        "item": {
            **_public_card(item),
            "payload": payload,
            "revision": item["revision"],
            "releaseId": item.get("releaseId"),
            "availability": item.get("availability") or "planned",
            "enrollOpen": enroll_open,
            "consultOnly": True,
            "courses": item.get("courses") or [],
            "facultyPending": item["type"] in {"faculty_role", "course", "program"} and not payload.get("teacherRefs") and not payload.get("publicDisplayName"),
        },
    }
    blocks = [
        {"id": "typed-hero", "type": "hero", "title": str(title)[:160], "body": str(description)[:1200], "variant": "split", "actions": [{"label": "咨询课程或方案", "href": "/contact"}]},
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
    if item["type"] == "insight":
        blocks = [
            {
                "id": "typed-hero",
                "type": "hero",
                "title": str(title)[:160],
                "body": str(description)[:1200],
                "variant": "split",
                "actions": [{"label": "交流与咨询", "href": "/contact"}],
            },
            {
                "id": "typed-cta",
                "type": "cta",
                "title": "想围绕这个话题继续交流？",
                "body": "欢迎联系团队，结合你的业务场景探讨实践方法。本文不构成效果承诺。",
                "href": "/contact",
                "label": "联系我们",
            },
        ]
    if item["type"] == "case_study":
        blocks = [
            {
                "id": "typed-hero",
                "type": "hero",
                "title": str(title)[:160],
                "body": str(description)[:1200],
                "variant": "split",
                "actions": [{"label": "咨询类似方案", "href": "/contact"}],
            },
            {"id": "typed-challenge", "type": "feature_split", "title": "业务挑战", "body": str(payload.get("challenge") or "")[:2000]},
            {"id": "typed-solution", "type": "feature_split", "title": "解决方案", "body": str(payload.get("solution") or "")[:2000]},
            {
                "id": "typed-cta",
                "type": "cta",
                "title": "想了解适合你的方案？",
                "body": "欢迎联系团队，结合业务场景交流落地路径。",
                "href": "/contact",
                "label": "预约沟通",
            },
        ]
    if item["type"] == "service_offer":
        consult_href = str(payload.get("consultHref") or "/contact")
        blocks = [
            {"id": "typed-hero", "type": "hero", "title": str(title)[:160], "body": str(description)[:1200], "variant": "split", "actions": [{"label": "咨询服务安排", "href": consult_href}]},
            {
                "id": "typed-cta",
                "type": "cta",
                "title": "服务价格与开通以官方渠道为准",
                "body": "本页仅展示服务内容与交付标准，不提供在线价格、下单或权益配置；具体安排请通过官方咨询渠道确认。",
                "href": consult_href,
                "label": "提交咨询",
            },
        ]
    return {"seo": {"title": str(title)[:120], "description": str(description)[:300]}, "blocks": blocks, "typed": typed}


def draft_detail_payload(item: dict[str, Any]) -> dict[str, Any]:
    """Same renderer input as the public detail page, with every outbound action made inert."""
    page = _detail_payload(_preview_path_for(item), item)
    for block in page["blocks"]:
        if block.get("actions"):
            block["actions"] = [{"label": action["label"], "href": "#draft-preview", "disabled": True} for action in block["actions"]]
        if block.get("href"):
            block["href"] = "#draft-preview"
            block["disabled"] = True
    page["typed"]["draft"] = True
    page["typed"]["item"]["consultOnly"] = True
    page["seo"]["robots"] = "noindex, nofollow"
    return page


def _preview_path_for(item: dict[str, Any]) -> str:
    return _public_card(item)["href"]


def _public_card(item: dict[str, Any]) -> dict[str, Any]:
    payload = public_payload(item["type"], item["payload"])
    entity_type = item["type"]
    slug = item["slug"]
    href = {
        "course": f"/courses/{slug}",
        "program": f"/programs/{slug}",
        "product": f"/products/{slug}",
        "faculty_role": f"/faculty/{slug}",
        "faculty_profile": f"/faculty/{slug}",
        "project_template": f"/projects/{slug}",
        "faq": f"/faq/{slug}",
        "article": f"/articles/{slug}",
        "service_offer": f"/services/{slug}",
        "case_study": f"/cases/{slug}",
        "insight": f"/insights/{slug}",
    }.get(entity_type, f"/{slug}")
    title = payload.get("title") or payload.get("name") or payload.get("publicDisplayName") or payload.get("question") or slug
    summary = payload.get("description") or payload.get("summary") or payload.get("excerpt") or payload.get("expertise") or payload.get("approvedBio") or payload.get("outcome") or payload.get("brief") or payload.get("approvedAnswer") or ""
    category = payload.get("direction") or payload.get("category") or payload.get("industry") or payload.get("kind") or entity_type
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
