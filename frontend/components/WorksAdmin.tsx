"use client";

import { useEffect, useState } from "react";

type Listing = {
  listingId: string;
  siteId: string;
  slug: string;
  title: string;
  state: string;
  editVersion: number;
  sourceStatus?: string;
  ownerProduct: string;
  revisionId: string;
  digest: string;
  grantRef: string;
};

export function WorksAdmin({ csrfToken, roles }: { csrfToken: string; roles: string[] }) {
  const canPublish = roles.some((role) => ["site_reviewer", "tenant_admin", "platform_admin"].includes(role));
  const [items, setItems] = useState<Listing[]>([]);
  const [error, setError] = useState("");
  const [reason, setReason] = useState("");

  async function reload() {
    const response = await fetch("/api/admin/works", { cache: "no-store" });
    if (!response.ok) {
      setError("无法读取成果审核列表");
      return;
    }
    const payload = (await response.json()) as { items?: Listing[] };
    setItems(payload.items || []);
    setError("");
  }

  useEffect(() => {
    void reload();
  }, []);

  async function act(listing: Listing, action: "approve" | "reject" | "publish" | "withdraw") {
    const response = await fetch(`/api/admin/works/${listing.listingId}/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ expectedEditVersion: listing.editVersion, reason }),
    });
    if (!response.ok) {
      setError(response.status === 503 ? "来源不可用，发布保持原状态" : "操作被服务端拒绝");
      return;
    }
    await reload();
  }

  return (
    <section>
      <h1 className="page-title">成果运营</h1>
      <p className="muted">审核与发布走服务端权限。发布前会回源核验版本与授权。源不可用时保持草稿或已批准状态。</p>
      {error ? <p role="alert">{error}</p> : null}
      <label>
        驳回原因
        <input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={400} />
      </label>
      <div className="admin-table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>站点</th>
              <th>作品</th>
              <th>状态</th>
              <th>源</th>
              <th>版本</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.listingId}>
                <td>{item.siteId}</td>
                <td>
                  {item.title} / {item.slug}
                </td>
                <td>{item.state}</td>
                <td>{item.sourceStatus || "UNKNOWN"}</td>
                <td>{item.revisionId}</td>
                <td>
                  {canPublish ? (
                    <div className="works-actions">
                      <button type="button" onClick={() => void act(item, "approve")}>
                        批准
                      </button>
                      <button type="button" onClick={() => void act(item, "reject")}>
                        驳回
                      </button>
                      <button type="button" onClick={() => void act(item, "publish")}>
                        发布
                      </button>
                      <button type="button" onClick={() => void act(item, "withdraw")}>
                        撤出
                      </button>
                    </div>
                  ) : (
                    <span>当前角色不能发布</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
