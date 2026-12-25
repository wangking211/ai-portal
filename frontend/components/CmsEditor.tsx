"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";

type Block = {
  type: string;
  kicker?: string;
  title?: string;
  body?: string;
  href?: string;
  label?: string;
  items?: { title?: string; name?: string; body?: string; summary?: string; href?: string; status?: string }[];
};

type Page = { seo: { title: string; description: string }; blocks: Block[] };

type RevisionPayload = {
  draft: { revision: number; state?: string; reviewNote?: string | null; pages: Record<string, Page> } | null;
  published: { revision: number } | null;
  revisions: { version: number; state: string; published_at: string | null; review_note?: string | null }[];
};

const BLOCK_TYPES = ["hero", "cards", "product_matrix", "cta", "lead_form", "faq", "course_catalog", "program_path", "solutions"];

export function CmsEditor({ siteId, csrfToken, roles }: { siteId: string; csrfToken: string; roles: string[] }) {
  const [data, setData] = useState<RevisionPayload | null>(null);
  const [route, setRoute] = useState("/");
  const [locale, setLocale] = useState("zh-CN");
  const [pages, setPages] = useState<Record<string, Page>>({});
  const [message, setMessage] = useState("");
  const [conflict, setConflict] = useState(false);
  const [loading, setLoading] = useState(true);
  const canEdit = roles.includes("site_editor") || roles.includes("tenant_admin") || roles.includes("platform_admin");
  const canPublish = roles.includes("site_reviewer") || roles.includes("tenant_admin") || roles.includes("platform_admin");
  const current = pages[route];
  const routes = useMemo(() => Object.keys(pages).sort(), [pages]);

  async function reload() {
    setLoading(true);
    const response = await fetch(`/api/admin/sites/${siteId}/revisions`);
    if (!response.ok) {
      setMessage("无法读取站点版本");
      setLoading(false);
      return;
    }
    const payload = (await response.json()) as RevisionPayload;
    setData(payload);
    setPages(payload.draft?.pages || {});
    if (payload.draft?.pages && !payload.draft.pages[route]) {
      setRoute(Object.keys(payload.draft.pages)[0] || "/");
    }
    setConflict(false);
    setLoading(false);
  }

  useEffect(() => {
    reload();
  }, [siteId]);

  function updatePage(next: Page) {
    setPages((prev) => ({ ...prev, [route]: next }));
  }

  async function saveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!current) return;
    const response = await fetch(`/api/admin/sites/${siteId}/draft`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({
        locale,
        route,
        seo: current.seo,
        blocks: current.blocks,
        expectedVersion: data?.draft?.revision,
      }),
    });
    const payload = await response.json();
    if (response.status === 409) {
      setConflict(true);
      setMessage("版本冲突：请重新加载，或确认后另存。未覆盖他人草稿。");
      return;
    }
    setMessage(response.ok ? `草稿已保存，版本 ${payload.revision}` : payload.detail || "保存失败");
    await reload();
  }

  async function submitReview() {
    const revision = data?.draft?.revision;
    if (!revision) return;
    const response = await fetch(`/api/admin/sites/${siteId}/submit`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ locale, revision }),
    });
    const payload = await response.json();
    setMessage(response.ok ? `已提交审核，版本 ${payload.revision}` : payload.detail || "提交失败");
    await reload();
  }

  async function publish() {
    const revision = data?.draft?.revision;
    if (!revision) return;
    const response = await fetch(`/api/admin/sites/${siteId}/publish`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ revision, expectedPointer: data?.published?.revision }),
    });
    const payload = await response.json();
    setMessage(response.ok ? `已发布版本 ${payload.revision}` : payload.detail || "发布失败");
    await reload();
  }

  async function reject() {
    const revision = data?.draft?.revision;
    const reason = window.prompt("退回原因");
    if (!revision || !reason) return;
    const response = await fetch(`/api/admin/sites/${siteId}/reject`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ locale, revision, reason }),
    });
    const payload = await response.json();
    setMessage(response.ok ? "已退回草稿" : payload.detail || "退回失败");
    await reload();
  }

  async function rollback(revision: number) {
    const response = await fetch(`/api/admin/sites/${siteId}/rollback`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ revision }),
    });
    const payload = await response.json();
    setMessage(response.ok ? `已回滚到版本 ${payload.revision}` : payload.detail || "回滚失败");
    await reload();
  }

  if (loading) return <p>正在加载已有草稿…</p>;
  if (!current) return <p>当前语言或路由没有可编辑页面。</p>;

  return (
    <div className="stack">
      <p className="banner">
        草稿预览不会对匿名访客公开。
        <a href={`/admin/preview?siteId=${siteId}&locale=${locale}&route=${encodeURIComponent(route)}&revision=${data?.draft?.revision || ""}`}>
          打开鉴权预览
        </a>
      </p>
      {data?.draft?.reviewNote ? <p className="muted">上次退回：{data.draft.reviewNote}</p> : null}
      <label>
        语言
        <select value={locale} onChange={(event) => setLocale(event.target.value)}>
          <option value="zh-CN">zh-CN</option>
          <option value="en-US">en-US</option>
        </select>
      </label>
      <label>
        路由
        <select value={route} onChange={(event) => setRoute(event.target.value)}>
          {routes.map((item) => (
            <option key={item} value={item}>{item}</option>
          ))}
        </select>
      </label>
      {canEdit ? (
        <form className="lead" onSubmit={saveDraft}>
          <label>SEO 标题<input value={current.seo.title} onChange={(event) => updatePage({ ...current, seo: { ...current.seo, title: event.target.value } })} required /></label>
          <label>SEO 描述<textarea value={current.seo.description} onChange={(event) => updatePage({ ...current, seo: { ...current.seo, description: event.target.value } })} required /></label>
          {current.blocks.map((block, index) => (
            <fieldset key={index}>
              <legend>块 {index + 1} · {block.type}</legend>
              <label>
                类型
                <select
                  value={block.type}
                  onChange={(event) => {
                    const blocks = current.blocks.slice();
                    blocks[index] = { ...block, type: event.target.value };
                    updatePage({ ...current, blocks });
                  }}
                >
                  {BLOCK_TYPES.map((item) => <option key={item} value={item}>{item}</option>)}
                </select>
              </label>
              {"kicker" in block || block.type === "hero" ? (
                <label>眉题<input value={block.kicker || ""} onChange={(event) => {
                  const blocks = current.blocks.slice();
                  blocks[index] = { ...block, kicker: event.target.value };
                  updatePage({ ...current, blocks });
                }} /></label>
              ) : null}
              <label>标题<input value={block.title || ""} onChange={(event) => {
                const blocks = current.blocks.slice();
                blocks[index] = { ...block, title: event.target.value };
                updatePage({ ...current, blocks });
              }} /></label>
              <label>正文<textarea value={block.body || ""} onChange={(event) => {
                const blocks = current.blocks.slice();
                blocks[index] = { ...block, body: event.target.value };
                updatePage({ ...current, blocks });
              }} /></label>
              {block.href || block.type === "cta" ? (
                <label>链接<input value={block.href || ""} onChange={(event) => {
                  const blocks = current.blocks.slice();
                  blocks[index] = { ...block, href: event.target.value };
                  updatePage({ ...current, blocks });
                }} /></label>
              ) : null}
              <button type="button" onClick={() => {
                if (!window.confirm("确认删除该内容块？")) return;
                updatePage({ ...current, blocks: current.blocks.filter((_, itemIndex) => itemIndex !== index) });
              }}>删除此块</button>
              <button type="button" disabled={index === 0} onClick={() => {
                const blocks = current.blocks.slice();
                [blocks[index - 1], blocks[index]] = [blocks[index], blocks[index - 1]];
                updatePage({ ...current, blocks });
              }}>上移</button>
            </fieldset>
          ))}
          <button type="button" onClick={() => updatePage({ ...current, blocks: [...current.blocks, { type: "hero", title: "新内容块", body: "请编辑" }] })}>新增内容块</button>
          <button className="btn" type="submit">保存草稿</button>
          <button className="btn" type="button" onClick={submitReview}>提交审核</button>
        </form>
      ) : <p className="muted">当前角色不能编辑草稿。</p>}
      {conflict ? <button type="button" onClick={reload}>重新加载服务器版本</button> : null}
      {canPublish ? (
        <div>
          <button className="btn" type="button" onClick={publish}>发布已审核版本</button>
          <button type="button" onClick={reject}>退回草稿</button>
        </div>
      ) : <p className="muted">当前角色不能发布。</p>}
      <h2>历史版本</h2>
      <table className="table">
        <thead><tr><th>版本</th><th>状态</th><th>发布时间</th><th>说明</th><th></th></tr></thead>
        <tbody>
          {(data?.revisions || []).map((item) => (
            <tr key={item.version}>
              <td>{item.version}</td>
              <td>{item.state}</td>
              <td>{item.published_at || "—"}</td>
              <td>{item.review_note || "—"}</td>
              <td>{canPublish && item.state === "published" ? <button type="button" onClick={() => rollback(item.version)}>回滚到此版本</button> : null}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p role="status">{message}</p>
    </div>
  );
}
