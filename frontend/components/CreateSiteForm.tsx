"use client";

import { FormEvent, useState } from "react";

export function CreateSiteForm({ csrfToken }: { csrfToken: string }) {
  const [message, setMessage] = useState("");

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const response = await fetch("/api/admin/sites", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({
        siteId: form.get("siteId"),
        host: form.get("host"),
        brand: form.get("brand"),
        locale: form.get("locale") || "zh-CN",
        theme: form.get("theme") || "brand",
      }),
    });
    const payload = await response.json();
    setMessage(response.ok ? `已创建 ${payload.siteId}，域名待内容发布后生效。` : payload.detail || "创建失败");
  }

  return (
    <form className="lead" onSubmit={onSubmit}>
      <h2>创建站点</h2>
      <label>业务键<input name="siteId" required /></label>
      <label>域名<input name="host" required placeholder="talent.portal.test" /></label>
      <label>品牌<input name="brand" required /></label>
      <label>语言<select name="locale" defaultValue="zh-CN"><option>zh-CN</option><option>en-US</option></select></label>
      <label>主题<input name="theme" defaultValue="brand" /></label>
      <button className="btn" type="submit">仅通过配置新增站点</button>
      <p role="status">{message}</p>
    </form>
  );
}
