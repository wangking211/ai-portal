"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { ConflictQueue } from "@/components/studio/ConflictQueue";
import { EntityEditor } from "@/components/studio/EntityEditor";
import { ReviewPanel } from "@/components/studio/ReviewPanel";
import { SitePanel } from "@/components/studio/SitePanel";
import { describeFailure, scopeKey, studio, type ContentDetail, type ContentItem, type ReleaseItem, type SiteMedia } from "@/lib/studio";

type SiteOption = { site_id: string; tenant_id?: string; locale?: string; theme?: string; organization_id?: string | null };

const TYPE_TABS = [
  { id: "", label: "总览" },
  { id: "course", label: "课程" },
  { id: "program", label: "培养方案" },
  { id: "product", label: "产品" },
  { id: "faculty_role", label: "师资角色" },
  { id: "faculty_profile", label: "师资档案" },
  { id: "project_template", label: "项目模板" },
  { id: "service_offer", label: "服务套餐" },
  { id: "case_study", label: "客户案例" },
  { id: "insight", label: "新闻洞察" },
  { id: "review", label: "审核队列" },
];

const PAGE_SIZE = 50;

export function ContentAdmin({ csrfToken, roles, sites }: { csrfToken: string; roles: string[]; sites: SiteOption[] }) {
  const canEdit = roles.some((role) => ["site_editor", "tenant_admin", "platform_admin"].includes(role));
  const canPublish = roles.some((role) => ["site_reviewer", "tenant_admin", "platform_admin"].includes(role));
  const isPlatform = roles.includes("platform_admin");
  const [siteId, setSiteId] = useState(sites[0]?.site_id || "");
  const [locale, setLocale] = useState(sites[0]?.locale || "zh-CN");
  const [type, setType] = useState("");
  const [typeTabs, setTypeTabs] = useState(TYPE_TABS);
  useEffect(() => {
    let active = true;
    fetch("/api/admin/content/types", { credentials: "include" })
      .then((response) => (response.ok ? response.json() : null))
      .then((body: { items?: { type: string; label: string }[] } | null) => {
        if (!active || !body?.items?.length) return;
        setTypeTabs([
          { id: "", label: "全部" },
          ...body.items.map((item) => ({ id: item.type, label: item.label })),
          { id: "review", label: "审核队列" },
        ]);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<ContentItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [listState, setListState] = useState<"idle" | "loading" | "error">("idle");
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<ContentDetail | null>(null);
  const [releases, setReleases] = useState<ReleaseItem[]>([]);
  const [media, setMedia] = useState<SiteMedia[]>([]);
  const [reviewing, setReviewing] = useState(false);
  const [message, setMessage] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [importPreview, setImportPreview] = useState<Record<string, unknown> | null>(null);
  const dirtyParts = useRef({ editor: false, site: false });
  const listCtl = useRef<AbortController | null>(null);
  const detailCtl = useRef<AbortController | null>(null);
  const actionInFlight = useRef(false);

  const site = sites.find((entry) => entry.site_id === siteId);
  const locales = Array.from(new Set(sites.map((entry) => entry.locale || "zh-CN")));
  const listScope = scopeKey({ tenantId: site?.tenant_id, organizationId: site?.organization_id, siteId, locale, type });
  const currentListScope = useRef(listScope);
  currentListScope.current = listScope;
  const currentDetailScope = useRef("");
  const queryRef = useRef(query);
  queryRef.current = query;

  const isDirty = () => dirtyParts.current.editor || dirtyParts.current.site;
  const onEditorDirty = useCallback((dirty: boolean) => {
    dirtyParts.current.editor = dirty;
  }, []);
  const onSiteDirty = useCallback((dirty: boolean) => {
    dirtyParts.current.site = dirty;
  }, []);

  function confirmDiscard(): boolean {
    if (!isDirty()) return true;
    return window.confirm("当前有未保存的修改，切换会丢弃这些修改。继续吗？");
  }

  const clearSelection = useCallback(() => {
    detailCtl.current?.abort();
    currentDetailScope.current = "";
    dirtyParts.current = { editor: false, site: false };
    setSelectedId("");
    setDetail(null);
    setReleases([]);
    setReviewing(false);
  }, []);

  const loadList = useCallback(
    async (append = false, cursor: string | null = null) => {
      if (!siteId || type === "conflicts") return;
      listCtl.current?.abort();
      const ctl = new AbortController();
      listCtl.current = ctl;
      const key = listScope;
      setListState("loading");
      const result = await studio.list(
        {
          siteId,
          locale,
          type: type && type !== "review" ? type : undefined,
          state: type === "review" ? "submitted" : undefined,
          q: queryRef.current.trim() || undefined,
          cursor: append ? cursor : undefined,
          limit: PAGE_SIZE,
        },
        ctl.signal,
      );
      if (ctl.signal.aborted || currentListScope.current !== key) return;
      if (!result.ok) {
        setListState("error");
        setMessage(result.status === 403 ? "无权读取内容库" : describeFailure(result));
        return;
      }
      setListState("idle");
      setItems((current) => (append ? [...current, ...result.data.items] : result.data.items));
      setNextCursor(result.data.nextCursor);
    },
    [siteId, locale, type, listScope],
  );

  useEffect(() => {
    clearSelection();
    setItems([]);
    setNextCursor(null);
    void loadList();
    return () => listCtl.current?.abort();
  }, [loadList, clearSelection]);

  useEffect(() => {
    if (!siteId) return;
    const ctl = new AbortController();
    setMedia([]);
    void studio.siteMedia(siteId, ctl.signal).then((result) => {
      if (!ctl.signal.aborted && result.ok) setMedia(result.data.media || []);
    });
    return () => ctl.abort();
  }, [siteId]);

  const loadDetail = useCallback(
    async (entityId: string) => {
      detailCtl.current?.abort();
      const ctl = new AbortController();
      detailCtl.current = ctl;
      const key = scopeKey({ tenantId: site?.tenant_id, organizationId: site?.organization_id, siteId, locale, type, entityId });
      currentDetailScope.current = key;
      const [detailResult, releaseResult] = await Promise.all([studio.detail(entityId, siteId, ctl.signal), studio.releases(siteId, entityId, locale, ctl.signal)]);
      if (ctl.signal.aborted || currentDetailScope.current !== key) return;
      if (!detailResult.ok) {
        clearSelection();
        setMessage(describeFailure(detailResult));
        return;
      }
      setDetail(detailResult.data);
      setReleases(releaseResult.ok ? releaseResult.data.items : []);
    },
    [site?.tenant_id, site?.organization_id, siteId, locale, type, clearSelection],
  );

  function openDetail(entityId: string) {
    if (busy) return;
    if (entityId !== selectedId && !confirmDiscard()) return;
    clearSelection();
    setSelectedId(entityId);
    void loadDetail(entityId);
  }

  async function refreshAfterWrite(note: string) {
    if (note) setMessage(note);
    dirtyParts.current = { editor: false, site: false };
    setReviewing(false);
    await loadList();
    if (selectedId) await loadDetail(selectedId);
  }

  function changeSite(next: string) {
    if (busy || next === siteId || !confirmDiscard()) return;
    const target = sites.find((entry) => entry.site_id === next);
    setMessage("");
    setImportPreview(null);
    setSiteId(next);
    setLocale(target?.locale || "zh-CN");
  }

  function changeLocale(next: string) {
    if (busy || next === locale || !confirmDiscard()) return;
    setMessage("");
    setLocale(next);
  }

  function changeType(next: string) {
    if (busy || next === type || !confirmDiscard()) return;
    setType(next);
  }

  async function transition(item: ContentItem, action: "submit" | "approve" | "reject" | "withdraw" | "archive") {
    if (actionInFlight.current) return;
    if (action === "reject" && !reason.trim()) {
      setMessage("驳回需要填写原因");
      return;
    }
    if (action === "withdraw" && !window.confirm(`全局撤回「${item.title || item.slug}」会让所有站点的公开页立即不可见。继续？`)) return;
    if (action === "archive" && !window.confirm(`归档「${item.title || item.slug}」后不能再发布。继续？`)) return;
    actionInFlight.current = true;
    setBusy(true);
    try {
      const result = await studio.transition(csrfToken, item.entityId, action, {
        expectedEditVersion: item.editVersion,
        reason: action === "reject" ? reason : undefined,
        confirmImpact: action === "withdraw" ? true : undefined,
      });
      if (!result.ok) {
        setMessage(describeFailure(result));
        if (result.status === 409) await loadList();
        return;
      }
      await refreshAfterWrite(
        { submit: "已提交审核", approve: "已批准修订（尚未发布到任何站点）", reject: "已驳回", withdraw: "已全局撤回", archive: "已归档" }[action],
      );
    } finally {
      actionInFlight.current = false;
      setBusy(false);
    }
  }

  async function dryRun(event: FormEvent) {
    event.preventDefault();
    const response = await fetch("/api/admin/content/import/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ siteId, locale }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      setMessage(describeFailure({ status: response.status, detail: String(payload.detail || "") }));
      return;
    }
    setImportPreview(payload);
    setMessage(payload.ok ? "dry-run 通过，仍保持草稿，不会自动发布。" : "dry-run 未通过");
  }

  async function importDraft() {
    if (!importPreview || typeof importPreview.dryRunHash !== "string") {
      setMessage("请先执行 dry-run");
      return;
    }
    const response = await fetch("/api/admin/content/import/draft", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({
        siteId,
        locale,
        dryRunHash: importPreview.dryRunHash,
        idempotencyKey: `import-${siteId}-${importPreview.dryRunHash}`.slice(0, 80),
        conflictPolicy: "block",
      }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      setMessage(describeFailure({ status: response.status, detail: String(payload.detail || "") }));
      return;
    }
    await refreshAfterWrite("已写入草稿绑定，公开页仍走原 CMS，直到审核发布。");
  }

  const binding = detail?.bindings?.find((entry) => entry.site_id === siteId && (entry.locale || "zh-CN") === locale) || null;
  const summary = (importPreview?.summary || {}) as Record<string, unknown>;

  return (
    <div>
      <h1 className="page-title admin-page-title">内容库</h1>
      <p className="muted">站点从授权列表选择。导入只写草稿；站点覆盖与源修订分开，发布前必须审核候选与私有预览，发布生成不可变快照。</p>
      <nav className="admin-content-tabs" aria-label="内容库分区">
        {typeTabs.map((tab) => (
          <button key={tab.id || "all"} type="button" className={type === tab.id ? "active" : undefined} disabled={busy} onClick={() => changeType(tab.id)}>
            {tab.label}
          </button>
        ))}
        {isPlatform ? (
          <button type="button" className={type === "conflicts" ? "active" : undefined} disabled={busy} onClick={() => changeType("conflicts")}>
            冲突队列
          </button>
        ) : null}
        <a href="/admin/works">作品审核</a>
        <a href="/admin">站点与页面</a>
      </nav>
      {type === "conflicts" ? (
        <ConflictQueue csrfToken={csrfToken} />
      ) : (
        <>
          <form className="admin-section" onSubmit={(event) => void dryRun(event)}>
            <label>
              站点
              <select value={siteId} disabled={busy} onChange={(event) => changeSite(event.target.value)}>
                {sites.map((entry) => (
                  <option key={entry.site_id} value={entry.site_id}>
                    {entry.site_id}
                  </option>
                ))}
              </select>
            </label>
            <label>
              语言
              <select value={locale} disabled={busy} onChange={(event) => changeLocale(event.target.value)}>
                {locales.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </label>
            <label>
              搜索
              <input value={query} maxLength={80} onChange={(event) => setQuery(event.target.value)} />
            </label>
            <label>
              驳回原因
              <input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={400} />
            </label>
            <button className="site-btn" type="button" disabled={busy} onClick={() => void loadList()}>
              查询
            </button>
            {canEdit ? (
              <button className="site-btn" type="submit" disabled={busy}>
                Dry-run
              </button>
            ) : null}
            {canEdit ? (
              <button className="site-btn" type="button" disabled={busy} onClick={() => void importDraft()}>
                导入草稿
              </button>
            ) : null}
          </form>
          {message ? <p role="status">{message}</p> : null}
          {importPreview ? (
            <section className="admin-section">
              <h2>导入预检</h2>
              <p>
                课程 {String(summary.courses ?? "-")} · 单元 {String(summary.modules ?? "-")} · 学时 {String(summary.hours ?? "-")} · 方案 {String(summary.programs ?? "-")} · 产品{" "}
                {String(summary.products ?? "-")} · 角色 {String(summary.facultyRoles ?? "-")}
              </p>
              <p>
                新增 {Array.isArray(importPreview.created) ? importPreview.created.length : 0} · 无变化 {Array.isArray(importPreview.unchanged) ? importPreview.unchanged.length : 0} · 冲突{" "}
                {Array.isArray(importPreview.conflicts) ? importPreview.conflicts.length : 0}
              </p>
              {Array.isArray(importPreview.errors) && importPreview.errors.length ? <p role="alert">{importPreview.errors.join("；")}</p> : null}
            </section>
          ) : null}
          <div className="admin-content-layout">
            <div className="admin-table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>实体</th>
                    <th>类型</th>
                    <th>状态</th>
                    <th>版本</th>
                    <th>流转</th>
                  </tr>
                </thead>
                <tbody>
                  {listState === "loading" && items.length === 0 ? (
                    <tr>
                      <td colSpan={5}>正在读取…</td>
                    </tr>
                  ) : null}
                  {listState !== "loading" && items.length === 0 ? (
                    <tr>
                      <td colSpan={5}>当前筛选没有内容</td>
                    </tr>
                  ) : null}
                  {items.map((item) => {
                    const siteBinding = item.bindings?.find((entry) => entry.site_id === siteId && (entry.locale || "zh-CN") === locale);
                    return (
                      <tr key={item.entityId} aria-selected={item.entityId === selectedId}>
                        <td>
                          <button type="button" className="admin-link" disabled={busy} onClick={() => openDetail(item.entityId)}>
                            {item.title || item.slug}
                          </button>
                          <br />
                          <small className="muted">
                            {siteBinding ? (siteBinding.currentReleaseId ? "本站已发布" : "本站已绑定") : "本站未绑定"}
                            {item.readOnlySource ? " · 只读源" : ""}
                          </small>
                        </td>
                        <td>{item.type}</td>
                        <td>{item.state}</td>
                        <td>
                          r{item.revision} / g{item.editVersion}
                        </td>
                        <td className="admin-content-actions">
                          {canEdit && item.state === "draft" ? (
                            <button type="button" disabled={busy} onClick={() => void transition(item, "submit")}>
                              提交
                            </button>
                          ) : null}
                          {canPublish && item.state === "submitted" ? (
                            <button type="button" disabled={busy} onClick={() => void transition(item, "approve")}>
                              批准
                            </button>
                          ) : null}
                          {canPublish && (item.state === "submitted" || item.state === "approved") ? (
                            <button type="button" disabled={busy} onClick={() => void transition(item, "reject")}>
                              驳回
                            </button>
                          ) : null}
                          {canPublish && item.state === "published" ? (
                            <button type="button" disabled={busy} onClick={() => void transition(item, "withdraw")}>
                              全局撤回
                            </button>
                          ) : null}
                          {(canEdit && (item.state === "draft" || item.state === "submitted")) || (canPublish && ["approved", "published", "withdrawn"].includes(item.state)) ? (
                            <button type="button" disabled={busy} onClick={() => void transition(item, "archive")}>
                              归档
                            </button>
                          ) : null}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {nextCursor ? (
                <button type="button" className="site-btn" disabled={busy || listState === "loading"} onClick={() => void loadList(true, nextCursor)}>
                  加载更多
                </button>
              ) : null}
            </div>
            {selectedId ? (
              <aside className="admin-section admin-content-detail" aria-label="内容详情">
                {!detail ? (
                  <p role="status">正在读取详情…</p>
                ) : (
                  <>
                    <h2>{detail.title || String(detail.payload?.title || detail.payload?.name || detail.payload?.publicDisplayName || detail.slug)}</h2>
                    <p>
                      {detail.type} · {detail.state} · r{detail.revision} · g{detail.editVersion} · {detail.availability}
                    </p>
                    <p>版本摘要：{detail.diff?.changed ? "相对上一修订有差异，待审" : "当前修订无待审差异或尚无上一版"}</p>
                    <EntityEditor
                      csrfToken={csrfToken}
                      detail={detail}
                      siteId={siteId}
                      locale={locale}
                      canEdit={canEdit}
                      onSaved={(note) => void refreshAfterWrite(note)}
                      onDirty={onEditorDirty}
                      onBusy={setBusy}
                    />
                    <SitePanel
                      csrfToken={csrfToken}
                      siteId={siteId}
                      locale={locale}
                      detail={detail}
                      binding={binding}
                      releases={releases}
                      media={media}
                      canEdit={canEdit}
                      canPublish={canPublish}
                      onChanged={(note) => void refreshAfterWrite(note)}
                      onReview={() => setReviewing(true)}
                      onDirty={onSiteDirty}
                      onBusy={setBusy}
                    />
                    <h3>关联反查</h3>
                    {detail.related?.length ? (
                      <ul>
                        {detail.related.map((item) => (
                          <li key={`${item.type}-${item.entityId}`}>
                            {item.type} · {item.title}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="muted">暂无关联项</p>
                    )}
                  </>
                )}
              </aside>
            ) : null}
          </div>
          {reviewing && detail && binding ? (
            <ReviewPanel
              key={`${siteId}|${locale}|${detail.entityId}|${binding.edit_version}`}
              csrfToken={csrfToken}
              siteId={siteId}
              locale={locale}
              entityId={detail.entityId}
              title={String(detail.payload?.title || detail.payload?.name || detail.payload?.publicDisplayName || detail.slug)}
              theme={site?.theme || "corporate-blue"}
              canPublish={canPublish}
              onPublished={(note) => void refreshAfterWrite(note)}
              onClose={() => setReviewing(false)}
            />
          ) : null}
        </>
      )}
    </div>
  );
}
