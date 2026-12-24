"use client";

import { FormEvent, useEffect, useState } from "react";

type RevisionPayload = {
  draft: { revision: number; pages: Record<string, { seo: { title: string; description: string }; blocks: unknown[] }> } | null;
  published: { revision: number } | null;
  revisions: { version: number; state: string; published_at: string | null }[];
};

export function CmsEditor({ siteId, csrfToken, roles }: { siteId: string; csrfToken: string; roles: string[] }) {
  const [data, setData] = useState<RevisionPayload | null>(null);
  const [message, setMessage] = useState("");
  const canEdit = roles.includes("site_editor") || roles.includes("tenant_admin") || roles.includes("platform_admin");
  const canPublish = roles.includes("site_reviewer") || roles.includes("tenant_admin") || roles.includes("platform_admin");

  async function reload() {
    const response = await fetch(`/api/admin/sites/${siteId}/revisions`);
    if (!response.ok) {
      setMessage("无法读取站点版本");
      return;
    }
    setData(await response.json());
  }

  useEffect(() => {
    reload();
  }, [siteId]);

  async function saveDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const response = await fetch(`/api/admin/sites/${siteId}/draft`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({
        route: form.get("route") || "/",
        seo: { title: form.get("title"), description: form.get("description") },
        blocks: [{ type: "hero", kicker: form.get("kicker"), title: form.get("heroTitle"), body: form.get("body") }],
        expectedVersion: data?.draft?.revision,
      }),
    });
    const payload = await response.json();
    setMessage(response.ok ? `草稿已保存，版本 ${payload.revision}` : payload.detail || "保存失败");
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

  const home = data?.draft?.pages?.["/"] || data?.published && null;

  return (
    <div className="stack">
      <p className="banner">草稿预览不会对匿名访客公开。<a href="/preview/">打开预览</a></p>
      {canEdit ? (
        <form className="lead" onSubmit={saveDraft}>
          <label>路由<input name="route" defaultValue="/" /></label>
          <label>SEO 标题<input name="title" defaultValue={home?.seo.title || ""} required /></label>
          <label>SEO 描述<textarea name="description" defaultValue={home?.seo.description || ""} required /></label>
          <label>眉题<input name="kicker" defaultValue="知习行" /></label>
          <label>主标题<input name="heroTitle" required /></label>
          <label>正文<textarea name="body" required /></label>
          <button className="btn" type="submit">保存草稿</button>
        </form>
      ) : <p className="muted">当前角色不能编辑草稿。</p>}
      {canPublish ? <button className="btn" type="button" onClick={publish}>发布当前草稿</button> : <p className="muted">当前角色不能发布。</p>}
      <h2>历史版本</h2>
      <table className="table">
        <thead><tr><th>版本</th><th>状态</th><th>发布时间</th><th></th></tr></thead>
        <tbody>
          {(data?.revisions || []).map((item) => (
            <tr key={item.version}>
              <td>{item.version}</td>
              <td>{item.state}</td>
              <td>{item.published_at || "—"}</td>
              <td>{canPublish && item.state === "published" ? <button type="button" onClick={() => rollback(item.version)}>回滚到此版本</button> : null}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p role="status">{message}</p>
    </div>
  );
}
