"use client";

import { FormEvent, useEffect, useMemo, useRef, useState } from "react";

type SiteOption = { site_id: string; locale?: string; organization_id?: string | null };
type Binding = {
  site_id: string;
  edit_version: number;
  published_pointer: number | null;
  pinned_revision: number;
  currentReleaseId?: string | null;
};
type ContentItem = {
  entityId: string;
  alias?: string;
  type: string;
  slug: string;
  state: string;
  revision: number;
  editVersion: number;
  availability: string;
  archived?: boolean;
  title?: string;
  siteIds?: string[];
  bindings?: Binding[];
  readOnlySource?: boolean;
};
type ContentDetail = ContentItem & {
  payload?: Record<string, unknown>;
  digest?: string | null;
  previewPath?: string;
  previewHref?: string;
  locale?: string;
  related?: { entityId: string; type: string; title: string }[];
  diff?: { currentDigest?: string | null; previousDigest?: string | null; changed?: boolean };
};
type ReleaseItem = { releaseId: string; revision: number; slug: string; revoked: boolean; reviewedAt: string };

const TYPE_TABS = [
  { id: "", label: "总览" },
  { id: "course", label: "课程" },
  { id: "program", label: "培养方案" },
  { id: "product", label: "产品" },
  { id: "faculty_role", label: "师资角色" },
  { id: "faculty_profile", label: "师资档案" },
  { id: "project_template", label: "项目模板" },
  { id: "review", label: "审核队列" },
];

export function ContentAdmin({
  csrfToken,
  roles,
  sites,
}: {
  csrfToken: string;
  roles: string[];
  sites: SiteOption[];
}) {
  const canEdit = roles.some((role) => ["site_editor", "tenant_admin", "platform_admin"].includes(role));
  const canPublish = roles.some((role) => ["site_reviewer", "tenant_admin", "platform_admin"].includes(role));
  const [siteId, setSiteId] = useState(sites[0]?.site_id || "");
  const [locale, setLocale] = useState(sites[0]?.locale || "zh-CN");
  const [type, setType] = useState("");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<ContentItem[]>([]);
  const [selected, setSelected] = useState<ContentDetail | null>(null);
  const [releases, setReleases] = useState<ReleaseItem[]>([]);
  const [releaseId, setReleaseId] = useState("");
  const [message, setMessage] = useState("");
  const [preview, setPreview] = useState<Record<string, unknown> | null>(null);
  const [reason, setReason] = useState("");
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const requestSeq = useRef(0);

  const filtered = useMemo(() => items, [items]);
  const reviewQueue = type === "review";
  const locales = Array.from(new Set(sites.map((site) => site.locale || "zh-CN")));

  async function load(nextType = type, nextQuery = query, nextSite = siteId) {
    const seq = ++requestSeq.current;
    const params = new URLSearchParams();
    if (nextType && nextType !== "review") params.set("type", nextType);
    if (reviewQueue || nextType === "review") params.set("state", "submitted");
    if (nextSite) params.set("siteId", nextSite);
    if (nextQuery) params.set("q", nextQuery);
    const response = await fetch(`/api/admin/content?${params.toString()}`, { cache: "no-store" });
    if (seq !== requestSeq.current) return;
    if (!response.ok) {
      setMessage(response.status === 403 ? "无权读取内容库" : "无法读取内容库");
      return;
    }
    const payload = await response.json();
    if (seq !== requestSeq.current) return;
    setItems(payload.items || []);
  }

  async function openDetail(entityId: string) {
    const seq = ++requestSeq.current;
    const response = await fetch(`/api/admin/content/${entityId}?siteId=${encodeURIComponent(siteId)}`, { cache: "no-store" });
    if (seq !== requestSeq.current) return;
    if (!response.ok) {
      setMessage("无法读取内容详情");
      return;
    }
    const payload = (await response.json()) as ContentDetail;
    setSelected(payload);
    setDraft(payload.payload || {});
    const releaseResponse = await fetch(
      `/api/admin/sites/${siteId}/content/${payload.entityId}/releases?locale=${encodeURIComponent(locale)}`,
      { cache: "no-store" },
    );
    if (releaseResponse.ok) {
      const body = await releaseResponse.json();
      setReleases(body.items || []);
      setReleaseId(body.items?.[0]?.releaseId || "");
    } else {
      setReleases([]);
    }
  }

  useEffect(() => {
    setSelected(null);
    setPreview(null);
    setReleases([]);
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteId, type, locale]);

  async function post(path: string, body: Record<string, unknown>) {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify(body),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      setMessage(typeof payload.detail === "string" ? payload.detail : "操作失败");
      return null;
    }
    return payload;
  }

  async function dryRun(event: FormEvent) {
    event.preventDefault();
    const payload = await post("/api/admin/content/import/validate", { siteId, locale });
    if (!payload) return;
    setPreview(payload);
    setMessage(payload.ok ? "dry-run 通过，仍保持草稿，不会自动发布。" : "dry-run 未通过");
  }

  async function importDraft() {
    if (!preview || typeof preview.dryRunHash !== "string") {
      setMessage("请先执行 dry-run");
      return;
    }
    const payload = await post("/api/admin/content/import/draft", {
      siteId,
      locale,
      dryRunHash: preview.dryRunHash,
      idempotencyKey: `import-${siteId}-${preview.dryRunHash}`.slice(0, 80),
      conflictPolicy: "block",
    });
    if (!payload) return;
    setMessage("已写入草稿绑定，公开页仍走原 CMS，直到审核发布。");
    await load();
  }

  async function act(item: ContentItem, action: "submit" | "approve" | "reject" | "withdraw" | "archive" | "publish" | "rollback" | "unpublish") {
    if (action === "publish" || action === "rollback" || action === "unpublish") {
      const binding = (item.bindings || []).find((entry) => entry.site_id === siteId);
      if (!binding) {
        setMessage("缺少站点绑定");
        return;
      }
      if (action === "rollback" && !releaseId) {
        setMessage("请选择本站历史发布快照");
        return;
      }
      const path = `/api/admin/sites/${siteId}/content/${action === "unpublish" ? "unpublish" : action}`;
      const payload = await post(path, {
        entityId: item.entityId,
        expectedVersion: binding.edit_version,
        locale,
        releaseId: action === "rollback" ? releaseId : undefined,
      });
      if (payload) {
        setMessage(action === "publish" ? "已生成本站不可变发布快照" : action === "rollback" ? "已回滚到选定历史快照" : "已撤回本站发布");
        await load();
        if (selected?.entityId === item.entityId) await openDetail(item.entityId);
      }
      return;
    }
    if (action === "reject" && !reason.trim()) {
      setMessage("驳回需要填写原因");
      return;
    }
    const payload = await post(`/api/admin/content/${item.entityId}/${action}`, {
      expectedEditVersion: item.editVersion,
      reason,
      confirmImpact: action === "withdraw" ? true : undefined,
    });
    if (payload) {
      setMessage("操作已提交到服务端");
      await load();
      if (selected?.entityId === item.entityId) await openDetail(item.entityId);
    }
  }

  async function saveEdit() {
    if (!selected || !canEdit || selected.readOnlySource) return;
    const saved = await post(`/api/admin/content/${selected.entityId}/revisions`, {
      expectedEditVersion: selected.editVersion,
      payload: draft,
    });
    if (saved) {
      setMessage("已保存为新草稿 revision，线上发布快照未改。");
      await load();
      await openDetail(selected.entityId);
    }
  }

  const summary = (preview?.summary || {}) as Record<string, unknown>;
  const modules = Array.isArray(draft.modules) ? (draft.modules as { id: string; title: string; hours: number; summary: string }[]) : [];

  return (
    <div>
      <h1 className="page-title admin-page-title">内容库</h1>
      <p className="muted">站点从授权列表选择。导入只写草稿；站点 override 与源 revision 分开，发布生成不可变快照。</p>
      <nav className="admin-content-tabs" aria-label="内容库分区">
        {TYPE_TABS.map((tab) => (
          <button key={tab.id || "all"} type="button" className={type === tab.id ? "active" : undefined} onClick={() => setType(tab.id)}>
            {tab.label}
          </button>
        ))}
        <a href="/admin/works">作品审核</a>
        <a href="/admin">站点与页面</a>
      </nav>
      <form className="admin-section" onSubmit={(event) => void dryRun(event)}>
        <label>
          站点
          <select
            value={siteId}
            onChange={(event) => {
              const next = sites.find((site) => site.site_id === event.target.value);
              setSiteId(event.target.value);
              setLocale(next?.locale || "zh-CN");
            }}
          >
            {sites.map((site) => (
              <option key={site.site_id} value={site.site_id}>
                {site.site_id}
              </option>
            ))}
          </select>
        </label>
        <label>
          语言
          <select value={locale} onChange={(event) => setLocale(event.target.value)}>
            {locales.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>
        <label>
          搜索
          <input value={query} onChange={(event) => setQuery(event.target.value)} />
        </label>
        <label>
          驳回原因
          <input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={400} />
        </label>
        <button className="site-btn" type="button" onClick={() => void load()}>
          刷新
        </button>
        {canEdit ? (
          <button className="site-btn" type="submit">
            Dry-run
          </button>
        ) : null}
        {canEdit ? (
          <button className="site-btn" type="button" onClick={() => void importDraft()}>
            导入草稿
          </button>
        ) : null}
      </form>
      {message ? <p role="status">{message}</p> : null}
      {preview ? (
        <section className="admin-section">
          <h2>导入预检</h2>
          <p>
            课程 {String(summary.courses ?? "-")} · 单元 {String(summary.modules ?? "-")} · 学时 {String(summary.hours ?? "-")} · 方案{" "}
            {String(summary.programs ?? "-")} · 产品 {String(summary.products ?? "-")} · 角色 {String(summary.facultyRoles ?? "-")}
          </p>
          <p>
            新增 {Array.isArray(preview.created) ? preview.created.length : 0} · 无变化 {Array.isArray(preview.unchanged) ? preview.unchanged.length : 0} · 冲突{" "}
            {Array.isArray(preview.conflicts) ? preview.conflicts.length : 0}
          </p>
          {Array.isArray(preview.errors) && preview.errors.length ? <p role="alert">{preview.errors.join("；")}</p> : null}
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
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={5}>当前筛选没有内容</td>
                </tr>
              ) : null}
              {filtered.map((item) => (
                <tr key={item.entityId}>
                  <td>
                    <button type="button" className="admin-link" onClick={() => void openDetail(item.entityId)}>
                      {item.title || item.slug}
                    </button>
                  </td>
                  <td>{item.type}</td>
                  <td>{item.state}</td>
                  <td>
                    r{item.revision} / g{item.editVersion}
                  </td>
                  <td className="admin-content-actions">
                    {canEdit && item.state === "draft" ? (
                      <button type="button" onClick={() => void act(item, "submit")}>
                        提交
                      </button>
                    ) : null}
                    {canPublish && item.state === "submitted" ? (
                      <button type="button" onClick={() => void act(item, "approve")}>
                        批准
                      </button>
                    ) : null}
                    {canPublish && (item.state === "submitted" || item.state === "approved") ? (
                      <button type="button" onClick={() => void act(item, "reject")}>
                        驳回
                      </button>
                    ) : null}
                    {canPublish && (item.state === "approved" || item.state === "published") ? (
                      <button type="button" onClick={() => void act(item, "publish")}>
                        发布到本站
                      </button>
                    ) : null}
                    {canPublish ? (
                      <button type="button" onClick={() => void act(item, "unpublish")}>
                        撤回本站
                      </button>
                    ) : null}
                    {canPublish && item.state === "published" ? (
                      <button type="button" onClick={() => void act(item, "withdraw")}>
                        全局撤回
                      </button>
                    ) : null}
                    {canPublish && item.state === "published" ? (
                      <button type="button" onClick={() => void act(item, "rollback")}>
                        回滚
                      </button>
                    ) : null}
                    {(canEdit && (item.state === "draft" || item.state === "submitted")) ||
                    (canPublish && ["approved", "published", "withdrawn"].includes(item.state)) ? (
                      <button type="button" onClick={() => void act(item, "archive")}>
                        归档
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {selected ? (
          <aside className="admin-section admin-content-detail" aria-label="内容详情">
            <h2>{selected.title || selected.slug}</h2>
            <p>
              {selected.type} · {selected.state} · r{selected.revision} · {selected.availability}
            </p>
            <p>
              授权预览：
              <a href={selected.previewHref || `/admin/preview?siteId=${siteId}&locale=${locale}&route=${selected.previewPath || "/"}`}>打开管理员预览</a>
            </p>
            <p>版本摘要：{selected.diff?.changed ? "相对上一 revision 有差异，待审" : "当前 revision 无待审差异或尚无上一版"}</p>
            {selected.readOnlySource ? <p>当前账号只能改本站展示，不能改共享源。</p> : null}
            <label>
              标题
              <input
                value={String(draft.title || draft.name || draft.publicDisplayName || "")}
                onChange={(event) =>
                  setDraft((current) => ({
                    ...current,
                    [selected.type === "product" ? "name" : selected.type === "faculty_profile" ? "publicDisplayName" : "title"]: event.target.value,
                  }))
                }
                disabled={!canEdit || selected.readOnlySource}
              />
            </label>
            <label>
              说明
              <textarea
                value={String(draft.description || draft.summary || draft.expertise || draft.approvedBio || draft.brief || draft.outcome || "")}
                onChange={(event) => {
                  const key =
                    selected.type === "course"
                      ? "description"
                      : selected.type === "product"
                        ? "summary"
                        : selected.type === "faculty_role"
                          ? "expertise"
                          : selected.type === "faculty_profile"
                            ? "approvedBio"
                            : selected.type === "program"
                              ? "outcome"
                              : "brief";
                  setDraft((current) => ({ ...current, [key]: event.target.value }));
                }}
                rows={5}
                disabled={!canEdit || selected.readOnlySource}
              />
            </label>
            {selected.type === "course" ? (
              <section>
                <h3>课程大纲</h3>
                {modules.map((module, index) => (
                  <div key={module.id || index} className="admin-section">
                    <input
                      value={module.title}
                      onChange={(event) => {
                        const next = modules.map((item, itemIndex) => (itemIndex === index ? { ...item, title: event.target.value } : item));
                        setDraft((current) => ({ ...current, modules: next, hours: next.reduce((sum, item) => sum + Number(item.hours || 0), 0) }));
                      }}
                    />
                    <input
                      type="number"
                      value={module.hours}
                      onChange={(event) => {
                        const next = modules.map((item, itemIndex) => (itemIndex === index ? { ...item, hours: Number(event.target.value) } : item));
                        setDraft((current) => ({ ...current, modules: next, hours: next.reduce((sum, item) => sum + Number(item.hours || 0), 0) }));
                      }}
                    />
                    <button
                      type="button"
                      disabled={index === 0}
                      onClick={() => {
                        const next = [...modules];
                        [next[index - 1], next[index]] = [next[index], next[index - 1]];
                        setDraft((current) => ({ ...current, modules: next }));
                      }}
                    >
                      上移
                    </button>
                    <button
                      type="button"
                      disabled={index === modules.length - 1}
                      onClick={() => {
                        const next = [...modules];
                        [next[index + 1], next[index]] = [next[index], next[index + 1]];
                        setDraft((current) => ({ ...current, modules: next }));
                      }}
                    >
                      下移
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        const next = modules.filter((_, itemIndex) => itemIndex !== index);
                        setDraft((current) => ({ ...current, modules: next, hours: next.reduce((sum, item) => sum + Number(item.hours || 0), 0) }));
                      }}
                    >
                      删除章节
                    </button>
                  </div>
                ))}
                <button
                  type="button"
                  onClick={() => {
                    const next = [...modules, { id: `m-${modules.length + 1}`, title: "新章节", hours: 1, summary: "待补充章节说明" }];
                    setDraft((current) => ({ ...current, modules: next, hours: next.reduce((sum, item) => sum + Number(item.hours || 0), 0) }));
                  }}
                >
                  增加章节
                </button>
                <p>学时合计：{String(draft.hours || 0)}。源映射：{draft.sourceCourseId ? String(draft.sourceCourseId) : "未映射，仅咨询"}。</p>
              </section>
            ) : null}
            {selected.type === "program" ? (
              <p>
                课程引用从已授权目录读取：{Array.isArray(draft.courseRefs) ? draft.courseRefs.join("、") : "无"}。选修口径：
                {String(draft.courseSelection || "required")}。
              </p>
            ) : null}
            {selected.type === "product" ? <p>能力证据状态只读；编辑不能自行标为 verified。</p> : null}
            {selected.type === "faculty_profile" ? <p>真人档案必须有有效授权；公开页不输出证件、电话或 grant。</p> : null}
            {selected.type === "project_template" ? <p>项目模板不是学员成果，样例不得当作作品发布。</p> : null}
            {canEdit && !selected.readOnlySource ? (
              <button className="site-btn" type="button" onClick={() => void saveEdit()}>
                保存为新草稿
              </button>
            ) : null}
            <h3>本站历史发布</h3>
            {releases.length ? (
              <select value={releaseId} onChange={(event) => setReleaseId(event.target.value)}>
                {releases.map((item) => (
                  <option key={item.releaseId} value={item.releaseId} disabled={item.revoked}>
                    {item.releaseId} · r{item.revision} · {item.slug}
                    {item.revoked ? " · 已撤权" : ""}
                  </option>
                ))}
              </select>
            ) : (
              <p className="muted">尚无本站发布快照</p>
            )}
            <h3>关联反查</h3>
            {selected.related?.length ? (
              <ul>
                {selected.related.map((item) => (
                  <li key={`${item.type}-${item.entityId}`}>
                    {item.type} · {item.title}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">暂无关联项</p>
            )}
          </aside>
        ) : null}
      </div>
    </div>
  );
}
