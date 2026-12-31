"use client";

import { useState } from "react";
import type { WorkspaceMe } from "@/lib/api";

const DETAIL_MESSAGES: Record<string, string> = {
  "no product entitlement": "当前组织未开通该应用，或权益已失效。",
  "origin rejected": "请求来源校验失败，已拒绝操作。",
  "csrf rejected": "安全校验失败，请刷新页面后重试。",
  "organization unauthorized": "当前组织成员关系无效，无法完成操作。",
  "session rotated": "登录会话已更新，请重新登录后再操作。",
  membership_inactive: "当前组织成员关系已失效。",
  entitlement_invalid: "权益数据异常，已拒绝访问。",
  "session host mismatch": "登录会话与当前站点不匹配，请重新登录。",
  "identity session ended": "中央登录会话已失效，请重新登录。",
  "directory unavailable": "权限或目录服务暂不可用，请稍后重试。",
};

function orgActive(org: WorkspaceMe["organizations"][number]): boolean {
  const status = (org.status || "active").toLowerCase();
  return org.active !== false && ["active", "member", "enabled"].includes(status);
}

function detailOrEmpty(payload: unknown): string {
  if (!payload || typeof payload !== "object") return "";
  const detail = (payload as { detail?: unknown }).detail;
  if (typeof detail !== "string") return "";
  if (/[\u4e00-\u9fff]/.test(detail)) return detail;
  return DETAIL_MESSAGES[detail] || "";
}

async function fetchWithTimeout(input: string, init: RequestInit, timeoutMs = 8000): Promise<Response> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(input, { ...init, signal: controller.signal });
  } finally {
    window.clearTimeout(timer);
  }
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
      const response = await fetchWithTimeout(`/api/apps/${encodeURIComponent(launchId)}/launch`, {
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
        setError(detailOrEmpty(payload) || "登录会话已失效，请重新登录后再打开应用。");
      } else if (response.status === 403) {
        setError(detailOrEmpty(payload) || "当前组织未开通该应用，或权益已失效。");
      } else if (response.status === 503) {
        setError(detailOrEmpty(payload) || "权限或目录服务暂不可用，请稍后重试。");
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
    document.querySelectorAll('form[data-portal-logout="1"]').forEach((node) => node.remove());
    const form = document.createElement("form");
    form.method = "post";
    form.action = "/auth/logout";
    form.dataset.portalLogout = "1";
    const token = document.createElement("input");
    token.type = "hidden";
    token.name = "csrf_token";
    token.value = me.csrfToken;
    form.appendChild(token);
    document.body.appendChild(form);
    form.submit();
    // If navigation never starts (offline/5xx/blocked), surface a retryable error.
    window.setTimeout(() => {
      if (form.isConnected) {
        setPending("");
        setStatus("");
        setError("退出未完成，请检查网络或稍后重试。");
      }
    }, 5000);
  }

  async function switchOrg(organizationId: string) {
    if (!organizationId || organizationId === me.organizationId || pending) return;
    setPending("switch");
    setStatus("正在确认组织成员关系并切换会话…");
    setError("");
    setSelectedOrg(organizationId);
    try {
      const body = new URLSearchParams({ organization_id: organizationId, csrf_token: me.csrfToken });
      const response = await fetchWithTimeout("/api/org/switch", {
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
        setError(detailOrEmpty(payload) || "登录会话已失效或已在其他操作中切换，请重新登录。");
      } else if (response.status === 403) {
        setError(detailOrEmpty(payload) || "无法切换到该组织：成员关系无效或会话校验失败。");
      } else if (response.status === 503) {
        setError(detailOrEmpty(payload) || "成员关系服务暂不可用，未切换组织，请稍后重试。");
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
