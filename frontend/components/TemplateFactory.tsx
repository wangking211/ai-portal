"use client";

import { FormEvent, useEffect, useState } from "react";

type Profile = { siteId: string; brand?: string; domain?: string; phase?: string; design?: { theme?: string } };

export function TemplateFactory({ csrfToken }: { csrfToken: string }) {
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [message, setMessage] = useState("");

  useEffect(() => {
    void fetch("/api/admin/talent-profiles")
      .then((response) => (response.ok ? response.json() : { profiles: [] }))
      .then((payload) => setProfiles(payload.profiles || []));
  }, []);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const profileId = String(form.get("profileId") || "");
    const response = await fetch("/api/admin/sites/from-template", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ siteId: profileId, profileId, locale: "zh-CN" }),
    });
    const payload = await response.json();
    setMessage(
      response.ok
        ? `已生成草稿 ${payload.siteId}，${payload.pages} 页。域名 ${payload.proposedDomain || "待提案"} 未验证，内容未发布。`
        : payload.detail || "模板创建失败",
    );
  }

  return (
    <form className="lead" onSubmit={onSubmit}>
      <h2>培养门户模板</h2>
      <p className="muted">只生成草稿站点。不会自动验证域名，也不会发布。education 站点不会被重建。</p>
      <label>
        培养方向
        <select name="profileId" required defaultValue="">
          <option value="" disabled>选择模板</option>
          {profiles.map((profile) => (
            <option key={profile.siteId} value={profile.siteId}>
              {profile.brand || profile.siteId} · {profile.phase || "planning"}
            </option>
          ))}
        </select>
      </label>
      <button className="btn" type="submit">生成草稿快照</button>
      <p role="status">{message}</p>
    </form>
  );
}
