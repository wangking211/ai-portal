"use client";

import { FormEvent, useEffect, useState } from "react";

type DomainRow = {
  host: string;
  verification_state?: string;
  tls_state?: string;
  is_primary?: number;
  canonical_origin?: string | null;
};

export function DomainAdmin({
  siteId,
  csrfToken,
  roles,
}: {
  siteId: string;
  csrfToken: string;
  roles: string[];
}) {
  const [domains, setDomains] = useState<DomainRow[]>([]);
  const [message, setMessage] = useState("");
  const canActivate = roles.includes("platform_admin");

  async function reload() {
    const response = await fetch(`/api/admin/sites/${siteId}/domains`);
    if (!response.ok) {
      setMessage(response.status === 403 ? "无权查看该站点域名" : "无法读取域名");
      return;
    }
    const payload = await response.json();
    setDomains(payload.domains || []);
  }

  useEffect(() => {
    void reload();
  }, [siteId]);

  async function onRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const host = String(new FormData(event.currentTarget).get("host") || "");
    const response = await fetch(`/api/admin/sites/${siteId}/domains/request`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ host }),
    });
    const payload = await response.json();
    setMessage(
      response.ok
        ? `已提案 ${payload.host}。请配置 TXT ${payload.recordName}，验证前不会对外提供内容。挑战码仅显示一次：${payload.challenge}`
        : payload.detail || "域名提案失败",
    );
    if (response.ok) await reload();
  }

  async function onVerify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const response = await fetch(`/api/admin/sites/${siteId}/domains/verify`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ host: data.get("host"), txtValue: data.get("txtValue") }),
    });
    const payload = await response.json();
    setMessage(response.ok ? `已验证 ${payload.host}。仍需证书就绪和平台审批后才能激活。` : payload.detail || "验证失败");
    if (response.ok) await reload();
  }

  async function onActivate(host: string) {
    const response = await fetch(`/api/admin/sites/${siteId}/domains/activate`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ host, primary: true }),
    });
    const payload = await response.json();
    setMessage(response.ok ? `已激活 ${payload.host}` : payload.detail || "激活失败");
    if (response.ok) await reload();
  }

  return (
    <section className="admin-section">
      <h2>域名</h2>
      <p className="muted">未知或未验证域名返回 404。编辑人可以提案和提交验证，激活仅平台域名操作员可执行。本页不会改 DNS。</p>
      <ul>
        {domains.map((item) => (
          <li key={item.host}>
            {item.host} · {item.verification_state || "unknown"} · TLS {item.tls_state || "pending"}
            {canActivate ? (
              <button type="button" onClick={() => void onActivate(item.host)}>
                激活
              </button>
            ) : null}
          </li>
        ))}
      </ul>
      <form className="lead" onSubmit={onRequest}>
        <label>
          提案域名
          <input name="host" required maxLength={120} />
        </label>
        <button className="btn" type="submit">
          申请验证
        </button>
      </form>
      <form className="lead" onSubmit={onVerify}>
        <label>
          待验证域名
          <input name="host" required maxLength={120} />
        </label>
        <label>
          TXT 挑战值
          <input name="txtValue" required maxLength={200} />
        </label>
        <button className="btn" type="submit">
          提交验证
        </button>
      </form>
      <p role="status">{message}</p>
    </section>
  );
}
