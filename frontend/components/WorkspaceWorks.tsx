"use client";

import { useEffect, useState } from "react";

type Listing = {
  listingId: string;
  slug: string;
  title: string;
  state: string;
  editVersion: number;
  reviewNote?: string | null;
  sourceStatus?: string;
};

export function WorkspaceWorks({ csrfToken }: { csrfToken: string }) {
  const [items, setItems] = useState<Listing[]>([]);
  const [sourceStatus, setSourceStatus] = useState("UNAVAILABLE");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function reload() {
    const response = await fetch("/api/workspace/works", { cache: "no-store" });
    if (!response.ok) {
      setError(response.status === 503 ? "来源暂不可用" : "无法读取我的展示申请");
      return;
    }
    const payload = (await response.json()) as { items?: Listing[]; sourceStatus?: string };
    setItems(payload.items || []);
    setSourceStatus(payload.sourceStatus || "UNAVAILABLE");
    setError("");
  }

  useEffect(() => {
    void reload();
  }, []);

  async function createDraft(form: FormData) {
    setBusy(true);
    const response = await fetch("/api/workspace/works", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({
        siteId: String(form.get("siteId") || ""),
        ownerProduct: "ai-course",
        workId: String(form.get("workId") || ""),
        revisionId: String(form.get("revisionId") || ""),
        slug: String(form.get("slug") || ""),
        title: String(form.get("title") || ""),
        summary: String(form.get("summary") || ""),
      }),
    });
    setBusy(false);
    if (!response.ok) {
      setError(response.status === 503 ? "来源暂不可用，未创建草稿" : "提交失败，请核对源授权与版本");
      return;
    }
    await reload();
  }

  async function act(listing: Listing, action: "submit" | "withdraw") {
    setBusy(true);
    const response = await fetch(`/api/workspace/works/${listing.listingId}/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ expectedEditVersion: listing.editVersion }),
    });
    setBusy(false);
    if (!response.ok) {
      setError("操作失败，请刷新后重试");
      return;
    }
    await reload();
  }

  return (
    <section className="ws-section">
      <h1 className="ws-title">我的成果展示</h1>
      <p>Portal 只提交展示申请，不修改课程原始成果。源状态：{sourceStatus === "AVAILABLE" ? "可回源" : "来源不可用"}。</p>
      {error ? <p role="alert">{error}</p> : null}
      <form
        className="works-filters"
        onSubmit={(event) => {
          event.preventDefault();
          void createDraft(new FormData(event.currentTarget));
        }}
      >
        <label>
          站点
          <input name="siteId" defaultValue="corporate" required />
        </label>
        <label>
          来源作品 ID
          <input name="workId" required />
        </label>
        <label>
          固定版本
          <input name="revisionId" required />
        </label>
        <label>
          公开 slug
          <input name="slug" required />
        </label>
        <label>
          公开标题
          <input name="title" maxLength={120} />
        </label>
        <label>
          公开摘要
          <input name="summary" maxLength={400} />
        </label>
        <button className="btn" type="submit" disabled={busy || sourceStatus !== "AVAILABLE"}>
          保存草稿
        </button>
      </form>
      {items.length === 0 ? <p>还没有展示申请。</p> : null}
      <ul className="works-admin-list">
        {items.map((item) => (
          <li key={item.listingId}>
            <strong>{item.title}</strong> · {item.slug} · {item.state}
            {item.reviewNote ? <p>审阅意见：{item.reviewNote}</p> : null}
            <div className="works-actions">
              <button type="button" disabled={busy} onClick={() => void act(item, "submit")}>
                提交审核
              </button>
              <button type="button" disabled={busy} onClick={() => void act(item, "withdraw")}>
                撤回
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
