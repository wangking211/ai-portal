"use client";

import { useState } from "react";

type OrgOption = { organization_id: string; name: string; active?: boolean; status?: string };

type WorkspaceMe = { csrfToken: string; organizationId: string; organizations: OrgOption[] };

function orgActive(org: OrgOption): boolean {
  const status = (org.status || "active").toLowerCase();
  return org.active !== false && ["active", "member", "enabled"].includes(status);
}

function detailOrEmpty(payload: unknown): string {
  if (!payload || typeof payload !== "object") return "";
  const detail = (payload as { detail?: unknown }).detail;
  return typeof detail === "string" && /[\u4e00-\u9fff]/.test(detail) ? detail : "";
}

export function WorkspaceActions({
  me,
  launchId,
}: {
  me: WorkspaceMe;
  launchId?: string;
}) {
  const [pending, setPending] = useState<"" | "launch" | "switch" | "logout">("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [selectedOrg, setSelectedOrg] = useState(me.organizationId);

  async function launch() {
    if (!launchId || pending) return;
    setPending("launch");
    setStatus("正在校验应用权益…");
    setError("");
    try {
      const response = await fetch(`/api/apps/${encodeURIComponent(launchId)}/launch`, {
        method: "POST",
        headers: { "X-CSRF-Token": me.csrfToken, Accept: "application/json" },
        credentials: "same-origin",
        cache: "no-store",
      });
      const payload = await response.json().catch(() => null);
      if (response.ok && payload?.launchUrl) {
        setStatus("正在打开应用…");
        window.location.assign(payload.launchUrl);
        return;
      }
      if (response.status === 401) {
        setError("登录会话已失效，请重新登录后再打开应用。");
      } else if (response.status === 403) {
        setError(detailOrEmpty(payload) || "当前组织未开通该应用，或权益已失效。");
      } else if (response.status === 503) {
        setError("权限或目录服务暂不可用，请稍后重试。");
      } else {
        setError("应用暂时无法打开，请稍后重试。");
      }
    } catch {
      setError("网络不可用，无法校验应用权益，请检查连接后重试。");
    } finally {
      setPending("");
      setStatus("");
    }
  }

  function logout() {
    if (pending) return;
    setPending("logout");
    setStatus("正在退出登录…");
    setError("");
    const form = document.createElement("form");
    form.method = "post";
    form.action = "/auth/logout";
    const token = document.createElement("input");
    token.type = "hidden";
    token.name = "csrf_token";
    token.value = me.csrfToken;
    form.appendChild(token);
    document.body.appendChild(form);
    form.submit();
  }

  async function switchOrg(organizationId: string) {
    if (!organizationId || organizationId === me.organizationId || pending) return;
    setPending("switch");
    setStatus("正在确认组织成员关系并切换会话…");
    setError("");
    setSelectedOrg(organizationId);
    try {
      const body = new URLSearchParams({ organization_id: organizationId, csrf_token: me.csrfToken });
      const response = await fetch("/api/org/switch", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body,
        credentials: "same-origin",
        cache: "no-store",
      });
      if (response.ok) {
        setStatus("组织已切换，正在刷新工作台…");
        window.location.assign("/workspace");
        return;
      }
      const payload = await response.json().catch(() => null);
      if (response.status === 401) {
        setError("登录会话已失效或已在其他操作中切换，请重新登录。");
      } else if (response.status === 403) {
        setError(detailOrEmpty(payload) || "无法切换到该组织：成员关系无效或会话校验失败。");
      } else if (response.status === 503) {
        setError("成员关系服务暂不可用，未切换组织，请稍后重试。");
      } else {
        setError("组织切换失败，当前组织保持不变，请稍后重试。");
      }
      setSelectedOrg(me.organizationId);
    } catch {
      setError("网络不可用，未切换组织，请检查连接后重试。");
      setSelectedOrg(me.organizationId);
    } finally {
      setPending("");
      setStatus("");
    }
  }

  if (launchId) {
    const message = error || status;
    return (
      <span className="ws-action-group">
        <button className="btn" type="button" onClick={launch} disabled={Boolean(pending)}>
          {pending === "launch" ? "正在打开…" : "打开"}
        </button>
        {message ? (
          <span className={error ? "ws-action-status ws-error" : "ws-action-status"} role={error ? "alert" : "status"} aria-live="polite">
            {message}
          </span>
        ) : null}
      </span>
    );
  }

  const message = error || status;
  return (
    <div className="ws-session-actions">
      <label>
        当前组织
        <select value={selectedOrg} disabled={Boolean(pending)} onChange={(event) => void switchOrg(event.target.value)}>
          {me.organizations.map((org) => (
            <option key={org.organization_id} value={org.organization_id} disabled={!orgActive(org)}>
              {org.name}{orgActive(org) ? "" : "（已停用）"}
            </option>
          ))}
        </select>
      </label>
      <button type="button" onClick={logout} disabled={Boolean(pending)}>
        {pending === "logout" ? "正在退出…" : "退出"}
      </button>
      {message ? (
        <span className={error ? "ws-action-status ws-error" : "ws-action-status"} role={error ? "alert" : "status"} aria-live="polite">
          {message}
        </span>
      ) : null}
    </div>
  );
}
