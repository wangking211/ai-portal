"""Minimal account pages for the unified Auth process.

Self-contained HTML (no external assets) consistent with the existing login
page. All caller-supplied values are escaped before rendering.
"""

from __future__ import annotations

import html


BASE_STYLE = """
    :root { color-scheme: light; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; background: #102027; color: #f4f7f6; }
    main { max-width: 42rem; margin: 7vh auto; padding: 2rem; background: #173039; border-radius: 6px; }
    main.narrow { max-width: 28rem; margin: 12vh auto; }
    h1 { font-family: Palatino, "Songti SC", serif; font-weight: 600; margin-top: 0; }
    h2 { font-size: 1.1rem; margin: 1.6rem 0 .6rem; color: #e6f1ee; }
    label { display: block; margin: 1rem 0 0.35rem; color: #d5e0de; }
    input, select { width: 100%; box-sizing: border-box; padding: 0.7rem; border: 1px solid #8aa; background: #0d1b21; color: inherit; border-radius: 3px; }
    button { margin-top: 1.25rem; padding: 0.75rem 1.1rem; border: 0; background: #c46b2c; color: #fff; cursor: pointer; border-radius: 3px; min-height: 44px; }
    button.secondary { background: #234851; }
    button.danger { background: #8b3b2d; }
    button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible { outline: 3px solid #ffd08a; outline-offset: 2px; }
    a { color: #ffd08a; }
    p { color: #d5e0de; line-height: 1.55; }
    .err { color: #ffb4a8; }
    .ok { color: #b6f0c8; }
    .muted { color: #a9bfbc; font-size: 0.9rem; }
    .row { display: flex; gap: 1rem; flex-wrap: wrap; align-items: flex-end; }
    .row > div { flex: 1 1 14rem; min-width: 0; }
    .actions { display: flex; gap: 0.8rem; flex-wrap: wrap; align-items: center; margin-top: 1rem; }
    .link-box { background: #0d1b21; border: 1px dashed #8aa; padding: 0.8rem; margin: 1rem 0; overflow-wrap: anywhere; user-select: all; }
    table { width: 100%; border-collapse: collapse; margin-top: 1rem; font-size: 0.9rem; }
    th, td { text-align: left; padding: 0.55rem 0.4rem; border-bottom: 1px solid #31545c; vertical-align: top; overflow-wrap: anywhere; }
    th { color: #b8cfcb; font-weight: 600; }
    .badge { display: inline-block; padding: 2px 6px; border-radius: 3px; background: #234851; font-size: 0.8rem; }
    .badge.used { background: #2c513b; }
    .badge.expired, .badge.revoked { background: #53312b; }
    .inline { display: inline; }
    @media (max-width: 600px) { main { margin: 0; padding: 1.2rem; border-radius: 0; } table { display: block; overflow-x: auto; } }
"""


def _page(title: str, body: str, *, narrow: bool = False) -> str:
    cls = "narrow" if narrow else ""
    return (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{html.escape(title)} · 知习行身份</title><style>{BASE_STYLE}</style></head>"
        f"<body><main class=\"{cls}\">{body}</main></body></html>"
    )


def _flash(error: str | None, ok: str | None) -> str:
    parts = []
    if error:
        parts.append(f'<p class="err" role="alert">{html.escape(error)}</p>')
    if ok:
        parts.append(f'<p class="ok" role="status">{html.escape(ok)}</p>')
    return "".join(parts)


def render_message(title: str, message: str, *, links: list[tuple[str, str]] | None = None) -> str:
    anchors = "".join(
        f'<a href="{html.escape(href, quote=True)}">{html.escape(label)}</a> '
        for href, label in (links or [])
    )
    body = f"<h1>{html.escape(title)}</h1><p>{html.escape(message)}</p><div class=\"actions\">{anchors}</div>"
    return _page(title, body, narrow=True)


def render_change_password(csrf_token: str, display_name: str, *, error: str | None = None) -> str:
    body = (
        "<h1>修改密码</h1>"
        f"<p>当前账号：{html.escape(display_name)}</p>"
        f"{_flash(error, None)}"
        '<form method="post" action="/account/password">'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
        '<label for="current_password">当前密码</label>'
        '<input id="current_password" name="current_password" type="password" autocomplete="current-password" required>'
        '<label for="new_password">新密码（至少 10 位）</label>'
        '<input id="new_password" name="new_password" type="password" autocomplete="new-password" minlength="10" maxlength="128" required>'
        '<label for="confirm_password">确认新密码</label>'
        '<input id="confirm_password" name="confirm_password" type="password" autocomplete="new-password" minlength="10" maxlength="128" required>'
        '<p class="muted">修改成功后所有登录会话和已签发令牌将失效，需要重新登录。</p>'
        '<div class="actions"><button type="submit">保存新密码</button>'
        '<a href="/oauth/logout">退出登录</a></div>'
        "</form>"
    )
    return _page("修改密码", body, narrow=True)


def render_register(invite: dict, csrf_token: str, *, error: str | None = None) -> str:
    body = (
        "<h1>完成账号注册</h1>"
        f"<p>邀请账号：<strong>{html.escape(str(invite.get('username') or ''))}</strong>"
        f" · {html.escape(str(invite.get('display_name') or ''))}</p>"
        f"<p class=\"muted\">租户：{html.escape(str(invite.get('tenant_id') or ''))} · 角色：{html.escape(str(invite.get('roles') or ''))}</p>"
        f"{_flash(error, None)}"
        '<form method="post">'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
        '<label for="password">设置密码（至少 10 位）</label>'
        '<input id="password" name="password" type="password" autocomplete="new-password" minlength="10" maxlength="128" required>'
        '<label for="confirm_password">确认密码</label>'
        '<input id="confirm_password" name="confirm_password" type="password" autocomplete="new-password" minlength="10" maxlength="128" required>'
        '<p class="muted">邀请链接仅能使用一次；过期或已使用后需管理员重新创建。</p>'
        '<button type="submit">创建账号</button>'
        "</form>"
    )
    return _page("完成账号注册", body, narrow=True)


def render_admin_invites(
    csrf_token: str,
    display_name: str,
    invitations: list[dict],
    *,
    created_link: str | None = None,
    created_username: str | None = None,
    error: str | None = None,
    ok: str | None = None,
) -> str:
    rows = []
    for invite in invitations:
        state = html.escape(str(invite.get("state") or ""))
        rows.append(
            "<tr>"
            f"<td>{html.escape(str(invite.get('username') or ''))}<br><span class=\"muted\">{html.escape(str(invite.get('display_name') or ''))}</span></td>"
            f"<td>{html.escape(str(invite.get('tenant_id') or ''))}</td>"
            f"<td>{html.escape(str(invite.get('roles') or ''))}</td>"
            f"<td>{html.escape(str(invite.get('created_at') or ''))}<br><span class=\"muted\">到期 {html.escape(str(invite.get('expires_at') or ''))}</span></td>"
            f"<td><span class=\"badge {state}\">{html.escape(_state_label(state))}</span></td>"
            "<td>"
            + (
                f'<form method="post" action="/admin/invites/{html.escape(str(invite.get("invite_id") or ""), quote=True)}/revoke" class="inline">'
                f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
                '<button type="submit" class="danger">撤销</button></form>'
                if invite.get("state") == "pending"
                else "—"
            )
            + "</td></tr>"
        )
    table = (
        "<table><thead><tr><th>账号</th><th>租户</th><th>角色</th><th>创建/到期</th><th>状态</th><th>操作</th></tr></thead>"
        f"<tbody>{''.join(rows) or '<tr><td colspan=\"6\">暂无邀请</td></tr>'}</tbody></table>"
    )
    created = ""
    if created_link:
        created = (
            f'<div class="link-box" role="status"><strong>一次性注册链接（仅显示本次）</strong><br>'
            f'{html.escape(created_link)}<br><span class="muted">账号 {html.escape(created_username or "")}；请通过可信渠道发给用户，链接使用后即失效。</span></div>'
        )
    body = (
        "<h1>账号邀请</h1>"
        f"<p>当前管理员：{html.escape(display_name)} · <a href=\"/account/password\">修改密码</a> · <a href=\"/oauth/logout\">退出登录</a></p>"
        f"{_flash(error, ok)}"
        f"{created}"
        "<h2>创建邀请</h2>"
        '<form method="post" action="/admin/invites">'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">'
        '<div class="row">'
        '<div><label for="username">用户名（小写字母/数字/._-，3-32 位）</label><input id="username" name="username" required pattern="[a-z0-9][a-z0-9._-]{2,31}" maxlength="32" autocomplete="off"></div>'
        '<div><label for="display_name">显示名称</label><input id="display_name" name="display_name" required maxlength="80"></div>'
        "</div>"
        '<div class="row">'
        '<div><label for="tenant_id">租户 ID</label><input id="tenant_id" name="tenant_id" value="demo-tenant-a" required maxlength="128"></div>'
        '<div><label for="role">角色</label><select id="role" name="role">'
        '<option value="learner">学习用户</option><option value="site_editor">站点编辑</option><option value="site_reviewer">站点审核</option>'
        '<option value="operator">运营</option><option value="tenant_admin">租户管理员</option><option value="platform_admin">平台管理员</option>'
        "</select></div>"
        "</div>"
        '<div class="row">'
        '<div><label for="organization_id">组织 ID</label><input id="organization_id" name="organization_id" value="org-a" required maxlength="128"></div>'
        '<div><label for="organization_name">组织名称</label><input id="organization_name" name="organization_name" value="知行集团" required maxlength="80"></div>'
        "</div>"
        '<div class="row">'
        '<div><label for="entitlements">权益（逗号分隔，可空）</label><input id="entitlements" name="entitlements" maxlength="300" placeholder="aicourse.access,deeptutor.access"></div>'
        '<div><label for="expiry_days">有效期</label><select id="expiry_days" name="expiry_days">'
        '<option value="1">1 天</option><option value="3">3 天</option><option value="7" selected>7 天</option><option value="14">14 天</option><option value="30">30 天</option>'
        "</select></div>"
        "</div>"
        '<button type="submit">生成一次性注册链接</button>'
        "</form>"
        "<h2>邀请记录</h2>"
        f"{table}"
        '<p class="muted">当前为邀请制注册：管理员生成链接，用户打开链接设置密码。公开自助注册仍需邮箱/手机验证服务商与未成年人保护策略后再启用。</p>'
    )
    return _page("账号邀请", body)


def _state_label(state: str) -> str:
    return {"pending": "待使用", "used": "已使用", "expired": "已过期", "revoked": "已撤销"}.get(state, state)
