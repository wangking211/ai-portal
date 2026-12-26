"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";

type Binding = {
  site_id: string;
  edit_version: number;
  published_pointer: number | null;
  pinned_revision: number;
};

type ContentItem = {
  entityId: string;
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
};

type ContentDetail = ContentItem & {
  payload?: Record<string, unknown>;
  digest?: string | null;
  previewPath?: string;
  related?: { entityId: string; type: string; title: string }[];
  diff?: { currentDigest?: string | null; previousDigest?: string | null; changed?: boolean };
};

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

export function ContentAdmin({ csrfToken, roles }: { csrfToken: string; roles: string[] }) {
  const canEdit = roles.some((role) => ["site_editor", "tenant_admin", "platform_admin"].includes(role));
  const canPublish = roles.some((role) => ["site_reviewer", "tenant_admin", "platform_admin"].includes(role));
  const [siteId, setSiteId] = useState("education");
  const [type, setType] = useState("");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<ContentItem[]>([]);
  const [selected, setSelected] = useState<ContentDetail | null>(null);
  const [message, setMessage] = useState("");
  const [preview, setPreview] = useState<Record<string, unknown> | null>(null);
  const [reason, setReason] = useState("");
  const [editText, setEditText] = useState("");

  const filtered = useMemo(() => items, [items]);
  const reviewQueue = type === "review";

  async function load(nextType = type, nextQuery = query) {
    const params = new URLSearchParams();
    if (nextType && nextType !== "review") params.set("type", nextType);
    if (reviewQueue || nextType === "review") params.set("state", "submitted");
    if (siteId) params.set("siteId", siteId);
    if (nextQuery) params.set("q", nextQuery);
    const response = await fetch(`/api/admin/content?${params.toString()}`, { cache: "no-store" });
    if (!response.ok) {
      setMessage(response.status === 403 ? "无权读取内容库" : "无法读取内容库");
      return;
    }
    const payload = await response.json();
    setItems(payload.items || []);
  }

  async function openDetail(entityId: string) {
    const response = await fetch(`/api/admin/content/${entityId}`, { cache: "no-store" });
    if (!response.ok) {
      setMessage("无法读取内容详情");
      return;
    }
    const payload = (await response.json()) as ContentDetail;
    setSelected(payload);
    const body = payload.payload || {};
    setEditText(String(body.description || body.summary || body.expertise || body.approvedBio || body.brief || body.outcome || ""));
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siteId, type]);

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
    const payload = await post("/api/admin/content/import/validate", { siteId });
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
      dryRunHash: preview.dryRunHash,
      idempotencyKey: `import-${siteId}-${preview.dryRunHash}`,
    });
    if (!payload) return;
    setMessage("已写入草稿绑定，公开页仍走原 CMS，直到审核发布。");
    await load();
  }

  async function act(item: ContentItem, action: "submit" | "approve" | "reject" | "withdraw" | "archive" | "publish" | "rollback") {
    if (action === "publish" || action === "rollback") {
      const binding = (item.bindings || []).find((entry) => entry.site_id === siteId);
      if (!binding) {
        setMessage("缺少站点绑定");
        return;
      }
      const path = action === "publish" ? `/api/admin/sites/${siteId}/content/publish` : `/api/admin/sites/${siteId}/content/rollback`;
      const payload = await post(path, {
        entityId: item.entityId,
        expectedVersion: binding.edit_version,
        locale: "zh-CN",
        revision: Math.max((binding.published_pointer || binding.pinned_revision) - 1, 1),
      });
      if (payload) {
        setMessage(action === "publish" ? "站点绑定已发布" : "已回退到上一发布版本");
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
    });
    if (payload) {
      setMessage("操作已提交到服务端");
      await load();
      if (selected?.entityId === item.entityId) await openDetail(item.entityId);
    }
  }

  async function saveEdit() {
    if (!selected || !canEdit) return;
    const payload = { ...(selected.payload || {}) };
    if (selected.type === "course") payload.description = editText;
    else if (selected.type === "product") payload.summary = editText;
    else if (selected.type === "faculty_role") payload.expertise = editText;
    else if (selected.type === "faculty_profile") payload.approvedBio = editText;
    else if (selected.type === "program") payload.outcome = editText;
    else payload.brief = editText;
    const saved = await post(`/api/admin/content/${selected.entityId}/revisions`, {
      expectedEditVersion: selected.editVersion,
      payload,
    });
    if (saved) {
      setMessage("已保存为新草稿 revision，线上 pinned 版本未改。");
      await load();
      await openDetail(selected.entityId);
    }
  }

  const summary = (preview?.summary || {}) as Record<string, unknown>;

  return (
    <div>
      <h1 className="page-title admin-page-title">内容库</h1>
      <p className="muted">统一管理课程、方案、产品、师资和项目模板。导入只写草稿；发布、驳回、撤回和回滚由服务端校验权限。</p>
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
          <input value={siteId} onChange={(event) => setSiteId(event.target.value)} />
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
          <p>作品样例导入数：{String(summary.workSamplesImported ?? 0)}。发布状态：仅草稿。</p>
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
                    r{item.revision} / e{item.editVersion}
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
                    {canPublish && (item.state === "published" || item.state === "approved") ? (
                      <button type="button" onClick={() => void act(item, "withdraw")}>
                        撤回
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
            <p>预览路径：{selected.previewPath}</p>
            {selected.previewPath && selected.state === "published" ? (
              <p>
                <a href={selected.previewPath} target="_blank" rel="noreferrer">
                  打开公开预览
                </a>
              </p>
            ) : (
              <p>未发布内容不对匿名访客公开，仅后台可见。</p>
            )}
            <p>版本摘要：{selected.diff?.changed ? "相对上一 revision 有差异，待审" : "当前 revision 无待审差异或尚无上一版"}</p>
            <label>
              可编辑说明
              <textarea value={editText} onChange={(event) => setEditText(event.target.value)} rows={5} />
            </label>
            {canEdit ? (
              <button className="site-btn" type="button" onClick={() => void saveEdit()}>
                保存为新草稿
              </button>
            ) : null}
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
            {selected.type === "course" ? (
              <p>模块数：{Array.isArray(selected.payload?.modules) ? selected.payload?.modules.length : 0}。师资未授权时保持待确认。</p>
            ) : null}
            {selected.type === "faculty_role" ? <p>角色模板不展示虚构姓名或头像。</p> : null}
          </aside>
        ) : null}
      </div>
    </div>
  );
}
