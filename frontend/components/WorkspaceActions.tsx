"use client";

export function WorkspaceActions({
  me,
  launchId,
}: {
  me: { csrfToken: string; organizationId: string; organizations: { organization_id: string; name: string }[] };
  launchId?: string;
}) {
  async function launch() {
    const response = await fetch(`/api/apps/${launchId}/launch`, {
      method: "POST",
      headers: { "X-CSRF-Token": me.csrfToken, Accept: "application/json" },
    });
    const payload = await response.json();
    if (response.ok && payload.launchUrl) window.location.href = payload.launchUrl;
  }

  function logout() {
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
    const body = new URLSearchParams({ organization_id: organizationId, csrf_token: me.csrfToken });
    await fetch("/api/org/switch", { method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" }, body });
    window.location.reload();
  }

  if (launchId) {
    return <button className="btn" type="button" onClick={launch}>打开</button>;
  }

  return (
    <>
      <label>
        当前组织
        <select defaultValue={me.organizationId} onChange={(event) => switchOrg(event.target.value)}>
          {me.organizations.map((org) => (
            <option key={org.organization_id} value={org.organization_id}>{org.name}</option>
          ))}
        </select>
      </label>
      <button type="button" onClick={logout}>退出</button>
    </>
  );
}
