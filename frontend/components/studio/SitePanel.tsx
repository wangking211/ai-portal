"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { describeFailure, parseJson, studio, type Binding, type ContentDetail, type ReleaseItem, type SiteMedia } from "@/lib/studio";

/** Mirrors content_types.OVERRIDE_FIELDS; the server rejects anything else with 422. */
const OVERRIDE_FIELDS: Record<string, { key: string; label: string }[]> = {
  product: [
    { key: "summary", label: "站点摘要" },
    { key: "scenario", label: "站点场景" },
  ],
  course: [
    { key: "description", label: "站点简介" },
    { key: "audience", label: "站点适用对象" },
  ],
  program: [
    { key: "audience", label: "站点适用对象" },
    { key: "outcome", label: "站点成果说明" },
  ],
  faculty_role: [{ key: "expertise", label: "站点职责说明" }],
  faculty_profile: [{ key: "approvedBio", label: "站点简介" }],
  project_template: [{ key: "brief", label: "站点项目说明" }],
};

type Form = { pinnedRevision: number; slug: string; visible: boolean; ordering: number; override: Record<string, string>; mediaRefs: string[] };

function formFrom(detail: ContentDetail, binding: Binding | null): Form {
  const rawOverride = binding ? parseJson<Record<string, unknown>>(binding.draft_override ?? binding.approved_override, {}) : {};
  const override: Record<string, string> = {};
  for (const [key, value] of Object.entries(rawOverride)) if (typeof value === "string") override[key] = value;
  return {
    pinnedRevision: binding ? binding.pinned_revision : detail.revision,
    slug: binding ? binding.slug : detail.slug,
    visible: binding ? Boolean(binding.visible) : true,
    ordering: binding ? binding.ordering : 0,
    override,
    mediaRefs: binding ? parseJson<string[]>(binding.media_refs, []) : [],
  };
}

export function SitePanel({
  csrfToken,
  siteId,
  locale,
  detail,
  binding,
  releases,
  media,
  canEdit,
  canPublish,
  onChanged,
  onReview,
  onDirty,
  onBusy,
}: {
  csrfToken: string;
  siteId: string;
  locale: string;
  detail: ContentDetail;
  binding: Binding | null;
  releases: ReleaseItem[];
  media: SiteMedia[];
  canEdit: boolean;
  canPublish: boolean;
  onChanged: (message: string) => void;
  onReview: () => void;
  onDirty: (dirty: boolean) => void;
  onBusy: (busy: boolean) => void;
}) {
  const initial = useMemo(() => formFrom(detail, binding), [detail, binding]);
  const [form, setForm] = useState<Form>(initial);
  const [releaseId, setReleaseId] = useState("");
  const [confirming, setConfirming] = useState<"rollback" | "unpublish" | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusyState] = useState(false);
  const inFlight = useRef(false);

  useEffect(() => {
    setForm(initial);
    setReleaseId("");
    setConfirming(null);
    setMessage("");
  }, [initial]);

  const dirty = JSON.stringify(form) !== JSON.stringify(initial);
  useEffect(() => onDirty(dirty), [dirty, onDirty]);

  const approvedMedia = media.filter((item) => item.approvalState === "approved" && item.license);
  const overrideFields = OVERRIDE_FIELDS[detail.type] || [];
  const target = releases.find((item) => item.releaseId === releaseId) || null;

  async function run<T>(action: () => Promise<{ ok: boolean; status: number; detail?: string } & T>, success: string) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusyState(true);
    onBusy(true);
    try {
      const result = await action();
      if (result.ok) {
        setConfirming(null);
        onChanged(success);
      } else {
        const failure = describeFailure({ status: result.status, detail: result.detail || "" });
        setMessage(result.status === 409 ? `${failure}。已刷新为服务端最新状态，请重新确认。` : failure);
        if (result.status === 409) onChanged("");
      }
    } finally {
      inFlight.current = false;
      setBusyState(false);
      onBusy(false);
    }
  }

  function bind() {
    const override: Record<string, string> = {};
    for (const field of overrideFields) {
      const value = (form.override[field.key] || "").trim();
      if (value) override[field.key] = value;
    }
    if (!form.slug.match(/^[a-z0-9][a-z0-9-]{0,63}$/)) {
      setMessage("slug 只能包含小写字母、数字和连字符");
      return;
    }
    if (!Number.isInteger(form.pinnedRevision) || form.pinnedRevision < 1 || form.pinnedRevision > detail.revision) {
      setMessage(`固定修订必须在 1–${detail.revision} 之间`);
      return;
    }
    void run(
      () =>
        studio.bind(csrfToken, siteId, {
          entityId: detail.entityId,
          locale,
          pinnedRevision: form.pinnedRevision,
          slug: form.slug,
          expectedVersion: binding ? binding.edit_version : null,
          override,
          visible: form.visible,
          ordering: form.ordering,
          mediaRefs: form.mediaRefs,
        }),
      binding ? "站点绑定已更新为草稿，需重新审核发布" : "已创建站点绑定（草稿）",
    );
  }

  return (
    <section aria-label="站点展示">
      <h3>
        站点展示 · {siteId} · {locale}
      </h3>
      {binding ? (
        <p>
          绑定 g{binding.edit_version} · 固定 r{binding.pinned_revision} · {binding.currentReleaseId || binding.published_pointer ? "已有线上版本" : "未发布"}
        </p>
      ) : (
        <p className="muted">本站该语言尚未绑定。</p>
      )}
      {message ? <p role="status">{message}</p> : null}
      <fieldset disabled={!canEdit || busy} className="studio-fieldset">
        <label>
          固定修订
          <input type="number" min={1} max={detail.revision} value={form.pinnedRevision} onChange={(event) => setForm({ ...form, pinnedRevision: Number(event.target.value) })} />
        </label>
        <label>
          Slug
          <input value={form.slug} maxLength={64} onChange={(event) => setForm({ ...form, slug: event.target.value.trim() })} />
        </label>
        <label>
          排序
          <input type="number" value={form.ordering} onChange={(event) => setForm({ ...form, ordering: Number(event.target.value) || 0 })} />
        </label>
        <label>
          <input type="checkbox" checked={form.visible} onChange={(event) => setForm({ ...form, visible: event.target.checked })} />
          在公开列表显示
        </label>
        {overrideFields.map((field) => (
          <label key={field.key}>
            {field.label}（留空则使用源内容）
            <textarea rows={3} maxLength={800} value={form.override[field.key] || ""} onChange={(event) => setForm({ ...form, override: { ...form.override, [field.key]: event.target.value } })} />
          </label>
        ))}
        <fieldset className="studio-fieldset">
          <legend>站点媒体（仅已审核且有授权）</legend>
          {approvedMedia.length === 0 ? <p className="muted">本站没有可用的已审核媒体。</p> : null}
          {approvedMedia.map((item) => (
            <label key={item.assetId}>
              <input
                type="checkbox"
                checked={form.mediaRefs.includes(item.assetId)}
                onChange={(event) =>
                  setForm({
                    ...form,
                    mediaRefs: event.target.checked ? [...form.mediaRefs, item.assetId] : form.mediaRefs.filter((ref) => ref !== item.assetId),
                  })
                }
              />
              {item.assetId} · {item.alt || "无替代文本"}
            </label>
          ))}
          {form.mediaRefs
            .filter((ref) => !approvedMedia.some((item) => item.assetId === ref))
            .map((ref) => (
              <p key={ref} className="studio-warnings">
                {ref} 未审核或无授权，发布将被拒绝。
                <button type="button" onClick={() => setForm({ ...form, mediaRefs: form.mediaRefs.filter((item) => item !== ref) })}>
                  移除
                </button>
              </p>
            ))}
        </fieldset>
        {canEdit ? (
          <button type="button" className="site-btn" onClick={bind} disabled={busy || (!dirty && Boolean(binding))}>
            {binding ? "保存站点绑定" : "绑定到本站"}
          </button>
        ) : null}
      </fieldset>
      {binding ? (
        <div className="studio-review-actions">
          <button type="button" className="site-btn" onClick={onReview} disabled={busy || dirty}>
            {canPublish ? "审核并发布到本站" : "查看发布候选与预览"}
          </button>
          {dirty ? <span className="muted">有未保存的绑定修改，保存后才能审核。</span> : null}
        </div>
      ) : null}

      <h3>本站历史发布</h3>
      {releases.length ? (
        <>
          <label>
            选择回滚目标
            <select value={releaseId} onChange={(event) => setReleaseId(event.target.value)} disabled={busy}>
              <option value="">— 请选择 —</option>
              {releases.map((item) => (
                <option key={item.releaseId} value={item.releaseId} disabled={item.revoked || item.releaseId === binding?.currentReleaseId}>
                  r{item.revision} · {item.slug} · {item.reviewedAt}
                  {item.revoked ? " · 已撤权" : ""}
                  {item.releaseId === binding?.currentReleaseId ? " · 当前线上" : ""}
                </option>
              ))}
            </select>
          </label>
          {canPublish && binding ? (
            <button type="button" disabled={busy || !target || target.revoked} onClick={() => setConfirming("rollback")}>
              回滚到所选版本
            </button>
          ) : null}
        </>
      ) : (
        <p className="muted">尚无本站发布快照</p>
      )}
      {canPublish && binding && (binding.currentReleaseId || binding.published_pointer) ? (
        <button type="button" disabled={busy} onClick={() => setConfirming("unpublish")}>
          撤回本站发布
        </button>
      ) : null}
      {confirming === "rollback" && target && binding ? (
        <div className="studio-confirm" role="alertdialog" aria-label="确认回滚">
          <p>
            将 {siteId} · {locale} 的公开指针切换到 r{target.revision}（slug {target.slug}，{target.reviewedAt} 审核）。服务端会重新校验授权、媒体与 slug；当前绑定版本 g{binding.edit_version}。
          </p>
          <button
            type="button"
            className="site-btn"
            disabled={busy}
            onClick={() =>
              void run(
                () => studio.rollback(csrfToken, siteId, { entityId: detail.entityId, locale, expectedVersion: binding.edit_version, releaseId: target.releaseId }),
                `已回滚到 r${target.revision}`,
              )
            }
          >
            确认回滚
          </button>
          <button type="button" disabled={busy} onClick={() => setConfirming(null)}>
            取消
          </button>
        </div>
      ) : null}
      {confirming === "unpublish" && binding ? (
        <div className="studio-confirm" role="alertdialog" aria-label="确认撤回">
          <p>撤回后 {siteId} · {locale} 的公开详情和列表立即不可见，历史快照保留但不会自动恢复。</p>
          <button
            type="button"
            className="site-btn"
            disabled={busy}
            onClick={() =>
              void run(() => studio.unpublish(csrfToken, siteId, { entityId: detail.entityId, locale, expectedVersion: binding.edit_version }), "已撤回本站发布")
            }
          >
            确认撤回
          </button>
          <button type="button" disabled={busy} onClick={() => setConfirming(null)}>
            取消
          </button>
        </div>
      ) : null}
    </section>
  );
}
