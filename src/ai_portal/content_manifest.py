"""Strict release dependency manifest validation (006B-01-R2A SH01).

State model:
- LEGACY_NULL: release exists and manifest column is absent (pre-017 schema) or SQL NULL.
  Only this genuine historical case may use the explicit legacy live-resolution policy.
- VALID: schema v1/v2 strict shape, canonical digest, complete ref/live-query match and
  immutable target release/revision/digest checks all pass.
- INVALID: stored value is empty/non-JSON/non-object, unknown version, malformed shape,
  digest mismatch, duplicate/missing block, ref mismatch, or target snapshot mismatch.
- MISSING: release row itself is absent (never treated as legacy).

v1 digest compatibility: schemaVersion 1 digests cover the `pinned` array exactly as
written by 006B-01-R2. It is read-only compatible and never rewritten/mutated.
v2 digest covers the whole approved body (schemaVersion, siteId, locale, pinned,
liveQueries) with sorted canonical JSON.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from .content_registry import article_live_queries, article_references

LEGACY_NULL = "LEGACY_NULL"
VALID = "VALID"
INVALID = "INVALID"
MISSING = "MISSING"
MANIFEST_V1 = 1
MANIFEST_V2 = 2
ALLOWED_REF_KINDS = {"course", "product", "program"}
ALLOWED_LOCALES = {"zh-CN", "en-US"}
MAX_LIVE_LIMIT = 12
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
BLOCK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

_MANIFEST_KEYS = {"schemaVersion", "siteId", "locale", "pinned", "liveQueries", "digest"}
_PINNED_BASE_KEYS = {"blockId", "entityId", "kind", "locale", "onUnavailable", "resolved"}
_PINNED_RESOLVED_KEYS = _PINNED_BASE_KEYS | {
    "targetEntityId",
    "releaseId",
    "revision",
    "schemaVersion",
    "pointerGeneration",
    "revisionDigest",
}
_LIVE_KEYS = {"blockId", "allowedKind", "limit", "scope", "onlyAuthorizedPublished"}


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def manifest_digest(manifest: dict[str, Any]) -> str:
    version = manifest.get("schemaVersion")
    if type(version) is not int:
        raise ValueError("manifest schema version invalid")
    if version == MANIFEST_V1:
        if not isinstance(manifest.get("pinned"), list):
            raise ValueError("manifest pinned invalid")
        body: Any = manifest["pinned"]
    elif version == MANIFEST_V2:
        body = {key: manifest.get(key) for key in ("schemaVersion", "siteId", "locale", "pinned", "liveQueries")}
    else:
        raise ValueError("manifest schema version unsupported")
    return "sha256:" + hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()


def _is_int(value: Any) -> bool:
    return type(value) is int


def _validate_pinned_entry(entry: Any, *, version: int) -> None:
    if not isinstance(entry, dict):
        raise ValueError("pinned entry must be object")
    block_id = entry.get("blockId")
    if not isinstance(block_id, str) or not BLOCK_ID_RE.fullmatch(block_id):
        raise ValueError("pinned blockId invalid")
    entity_id = entry.get("entityId")
    if not isinstance(entity_id, str) or not entity_id.strip() or len(entity_id) > 160:
        raise ValueError("pinned entityId invalid")
    if entry.get("kind") not in ALLOWED_REF_KINDS:
        raise ValueError("pinned kind invalid")
    if entry.get("locale") not in ALLOWED_LOCALES:
        raise ValueError("pinned locale invalid")
    if entry.get("onUnavailable") != "omit":
        raise ValueError("pinned onUnavailable invalid")
    resolved = entry.get("resolved")
    if type(resolved) is not bool:
        raise ValueError("pinned resolved invalid")
    if not resolved:
        if version == MANIFEST_V2:
            if set(entry) != _PINNED_BASE_KEYS:
                raise ValueError("unresolved pinned has unexpected fields")
            # A stored approved release manifest must be fully resolved; unresolved is only a candidate state.
            raise ValueError("stored pinned entry unresolved")
        raise ValueError("pinned entry unresolved")
    if set(entry) != _PINNED_RESOLVED_KEYS:
        raise ValueError("pinned entry fields invalid")
    target_id = entry.get("targetEntityId")
    if not isinstance(target_id, str) or not target_id.strip() or len(target_id) > 160:
        raise ValueError("pinned targetEntityId invalid")
    release_id = entry.get("releaseId")
    if not isinstance(release_id, str) or not release_id.strip() or len(release_id) > 120:
        raise ValueError("pinned releaseId invalid")
    if not _is_int(entry.get("revision")) or entry["revision"] < 1:
        raise ValueError("pinned revision invalid")
    schema_version = entry.get("schemaVersion")
    if not isinstance(schema_version, str) or not schema_version.strip() or len(schema_version) > 80:
        raise ValueError("pinned schemaVersion invalid")
    if not _is_int(entry.get("pointerGeneration")) or entry["pointerGeneration"] < 0:
        raise ValueError("pinned pointerGeneration invalid")
    digest = entry.get("revisionDigest")
    if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
        raise ValueError("pinned revisionDigest invalid")


def _validate_live_entry(entry: Any) -> None:
    if not isinstance(entry, dict) or set(entry) != _LIVE_KEYS:
        raise ValueError("live query fields invalid")
    if not isinstance(entry.get("blockId"), str) or not BLOCK_ID_RE.fullmatch(entry["blockId"]):
        raise ValueError("live query blockId invalid")
    if entry.get("allowedKind") not in ALLOWED_REF_KINDS:
        raise ValueError("live query kind invalid")
    if not _is_int(entry.get("limit")) or not (1 <= entry["limit"] <= MAX_LIVE_LIMIT):
        raise ValueError("live query limit invalid")
    if entry.get("scope") != "current-site-locale":
        raise ValueError("live query scope invalid")
    if entry.get("onlyAuthorizedPublished") is not True:
        raise ValueError("live query must require authorized published content")


def validate_manifest_structure(
    manifest: Any,
    *,
    site_id: str,
    locale: str,
    payload: dict[str, Any],
) -> None:
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be object")
    if set(manifest) != _MANIFEST_KEYS:
        raise ValueError("manifest fields invalid")
    version = manifest.get("schemaVersion")
    if not _is_int(version) or version not in {MANIFEST_V1, MANIFEST_V2}:
        raise ValueError("manifest schema version unsupported")
    if manifest.get("siteId") != site_id or not isinstance(manifest.get("siteId"), str):
        raise ValueError("manifest site scope mismatch")
    if manifest.get("locale") != locale or not isinstance(manifest.get("locale"), str):
        raise ValueError("manifest locale scope mismatch")
    pinned = manifest.get("pinned")
    live = manifest.get("liveQueries")
    if not isinstance(pinned, list) or not isinstance(live, list):
        raise ValueError("manifest lists invalid")
    if len(pinned) > 50 or len(live) > 20:
        raise ValueError("manifest expansion exceeded")
    digest = manifest.get("digest")
    if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
        raise ValueError("manifest digest invalid")
    if digest != manifest_digest(manifest):
        raise ValueError("manifest digest mismatch")

    seen_blocks: set[str] = set()
    if not pinned and version == MANIFEST_V2:
        # Empty pinned list is valid for articles with no content_ref blocks; still keep shape strict.
        pass
    if version == MANIFEST_V1 and live:
        raise ValueError("v1 manifest liveQueries must be empty")
    for entry in pinned:
        _validate_pinned_entry(entry, version=version)
        if entry["blockId"] in seen_blocks:
            raise ValueError("duplicate manifest blockId")
        seen_blocks.add(entry["blockId"])
    for entry in live:
        _validate_live_entry(entry)
        if entry["blockId"] in seen_blocks:
            raise ValueError("duplicate manifest blockId")
        seen_blocks.add(entry["blockId"])

    # Complete ref match against the approved revision payload.
    expected_refs = sorted(
        (
            ref["blockId"],
            ref["entityId"],
            ref["expectedKind"],
            ref["locale"],
        )
        for ref in article_references(payload)
    )
    actual_refs = sorted(
        (
            entry["blockId"],
            entry["entityId"],
            entry["kind"],
            entry["locale"],
        )
        for entry in pinned
    )
    if expected_refs != actual_refs:
        raise ValueError("manifest pinned refs do not match revision")

    expected_live = sorted(
        (item["blockId"], item["allowedKind"], item["limit"])
        for item in article_live_queries(payload)
    )
    actual_live = sorted(
        (entry["blockId"], entry["allowedKind"], entry["limit"])
        for entry in live
    )
    if expected_live != actual_live:
        raise ValueError("manifest liveQueries do not match revision")
    if version == MANIFEST_V1 and expected_live:
        raise ValueError("v1 manifest cannot approve live_query blocks")


def validate_manifest_targets(store: Any, manifest: dict[str, Any], *, site_id: str) -> None:
    """Verify every pinned entry references the immutable approved target snapshot.

    This validates the frozen release/revision/digest recorded at approval time. Current
    pointer/authorization checks are intentionally separate so a later target replacement
    omits the pinned block instead of silently substituting the new release.
    """
    for entry in manifest["pinned"]:
        target = store.resolve_for_site(site_id, entry["entityId"])
        if not target or target["entity_type"] != entry["kind"]:
            raise ValueError("pinned target missing or wrong kind")
        if target["entity_id"] != entry["targetEntityId"]:
            raise ValueError("pinned target identity mismatch")
        revision = store.get_revision(target["entity_id"], entry["revision"])
        if not revision or revision["source_digest"] != entry["revisionDigest"]:
            raise ValueError("pinned revision digest mismatch")
        stored_schema = revision["schema_version"] if "schema_version" in revision.keys() else None
        from .content_registry import effective_schema_version

        if effective_schema_version(target["entity_type"], stored_schema) != entry["schemaVersion"]:
            raise ValueError("pinned schema version mismatch")
        release = store.get_release(entry["releaseId"])
        if not release:
            raise ValueError("pinned release missing")
        keys = release.keys()
        if (
            release["site_id"] != site_id
            or release["entity_id"] != target["entity_id"]
            or release["locale"] != entry["locale"]
            or int(release["entity_revision"]) != entry["revision"]
        ):
            raise ValueError("pinned release mismatch")


def validate_release_manifest(
    store: Any,
    release_row: Any,
    *,
    entity_type: str,
    payload: Any,
) -> dict[str, Any]:
    """Return typed {state, manifest, reason} without ever raising on malformed stored values."""
    if release_row is None:
        return {"state": MISSING, "manifest": None, "reason": "release row missing"}
    if entity_type != "article":
        return {"state": LEGACY_NULL, "manifest": None, "reason": "manifest not applicable"}
    if "dependency_manifest" not in release_row.keys():
        return {"state": LEGACY_NULL, "manifest": None, "reason": "manifest column absent (pre-017)"}
    raw = release_row["dependency_manifest"]
    if raw is None:
        return {"state": LEGACY_NULL, "manifest": None, "reason": "historical release manifest is NULL"}
    if not isinstance(raw, str) or not raw.strip():
        return {"state": INVALID, "manifest": None, "reason": "manifest empty or non-text"}
    try:
        manifest = json.loads(raw)
    except (TypeError, ValueError):
        return {"state": INVALID, "manifest": None, "reason": "manifest malformed JSON"}
    if not isinstance(payload, dict):
        return {"state": INVALID, "manifest": None, "reason": "revision payload invalid"}
    try:
        validate_manifest_structure(
            manifest,
            site_id=str(release_row["site_id"]),
            locale=str(release_row["locale"]),
            payload=payload,
        )
        validate_manifest_targets(store, manifest, site_id=str(release_row["site_id"]))
    except ValueError as exc:
        return {"state": INVALID, "manifest": None, "reason": str(exc)}
    return {"state": VALID, "manifest": manifest, "reason": None}
