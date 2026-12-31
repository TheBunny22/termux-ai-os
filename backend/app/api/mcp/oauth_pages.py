"""Mobile-first dark-theme HTML pages for the Termux AI OS OAuth 2.1 browser flow."""

from __future__ import annotations

import html

_STYLE = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body {
  margin: 0; min-height: 100svh; display: grid; place-items: center; padding: 16px;
  font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
  background: #0b0f17; color: #e6edf3; line-height: 1.45;
}
.card {
  width: 100%; max-width: 420px; background: #131a26; border: 1px solid #243044;
  border-radius: 16px; padding: 22px; box-shadow: 0 12px 32px rgba(0,0,0,.45);
}
.brand {
  display: inline-block; font-size: 12px; font-weight: 600; letter-spacing: .04em;
  text-transform: uppercase; color: #60a5fa; margin-bottom: 8px;
}
h1 { margin: 0 0 8px; font-size: 20px; font-weight: 650; }
p { margin: 0 0 14px; font-size: 14px; color: #a7b4c8; }
.meta {
  background: #0e1420; border: 1px solid #243044; border-radius: 10px;
  padding: 10px 12px; margin-bottom: 14px; font-size: 13px;
}
.meta div { display: flex; justify-content: space-between; gap: 10px; padding: 2px 0; }
.meta span { color: #8c9bb3; }
.meta strong { color: #e6edf3; word-break: break-all; text-align: right; }
label.field { display: block; font-size: 13px; color: #b8c4d8; margin-bottom: 12px; }
input[type="text"], input[type="password"] {
  width: 100%; margin-top: 6px; padding: 11px 12px; border-radius: 10px;
  border: 1px solid #2d3c54; background: #0b1019; color: #e6edf3; font-size: 15px;
}
input:focus { outline: 2px solid #3b82f6; border-color: #3b82f6; }
.option {
  display: flex; gap: 10px; align-items: flex-start; padding: 12px; margin-bottom: 10px;
  border: 1px solid #243044; border-radius: 12px; background: #0e1420; cursor: pointer;
}
.option input { margin-top: 3px; accent-color: #3b82f6; }
.option-title { font-size: 14px; font-weight: 600; color: #e6edf3; }
.option-desc { font-size: 12px; color: #8c9bb3; margin-top: 2px; }
.warn {
  background: rgba(245, 158, 11, .12); border: 1px solid rgba(245, 158, 11, .4);
  color: #fcd34d; border-radius: 10px; padding: 10px 12px; font-size: 12px; margin-bottom: 14px;
}
.err {
  background: rgba(239, 68, 68, .12); border: 1px solid rgba(239, 68, 68, .45);
  color: #fca5a5; border-radius: 10px; padding: 10px 12px; font-size: 13px; margin-bottom: 14px;
}
.actions { display: flex; gap: 10px; margin-top: 6px; }
.btn, button {
  flex: 1; display: inline-flex; align-items: center; justify-content: center;
  padding: 11px 14px; border-radius: 10px; font-size: 14px; font-weight: 600;
  text-decoration: none; border: 1px solid transparent; cursor: pointer;
}
.btn-primary { background: #2563eb; color: #fff; }
.btn-primary:hover { background: #1d4ed8; }
.btn-secondary { background: #1b2434; border-color: #2d3c54; color: #dbe5f4; }
.btn-full { width: 100%; }
"""


def _shell(title: str, body: str, *, extra_head: str = "") -> str:
    return (
        "<!doctype html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"{extra_head}<title>{html.escape(title)} · Termux AI OS</title>"
        f"<style>{_STYLE}</style></head><body><main class=\"card\">"
        '<div class="brand">Termux AI OS</div>'
        f"{body}</main></body></html>"
    )


def login_page(
    *,
    action_url: str,
    req_id: str,
    csrf_token: str,
    client_name: str,
    redirect_domain: str,
    error: str | None = None,
) -> str:
    err_html = f'<div class="err" role="alert">{html.escape(error)}</div>' if error else ""
    body = (
        "<h1>Sign in to authorize</h1>"
        f"<p>Sign in with your admin account to connect "
        f"<strong>{html.escape(client_name)}</strong>.</p>"
        '<div class="meta">'
        f"<div><span>Client</span><strong>{html.escape(client_name)}</strong></div>"
        f"<div><span>Redirect domain</span><strong>{html.escape(redirect_domain)}</strong></div>"
        "</div>"
        f"{err_html}"
        f'<form method="post" action="{html.escape(action_url, quote=True)}" autocomplete="on">'
        f'<input type="hidden" name="req" value="{html.escape(req_id, quote=True)}"/>'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}"/>'
        '<label class="field">Username'
        '<input type="text" name="username" required autocomplete="username" autofocus/></label>'
        '<label class="field">Password'
        '<input type="password" name="password" required autocomplete="current-password"/></label>'
        '<button type="submit" class="btn btn-primary btn-full">Sign in &amp; Continue</button>'
        "</form>"
    )
    return _shell("Sign in", body)


def consent_page(
    *,
    action_url: str,
    req_id: str,
    csrf_token: str,
    client_name: str,
    redirect_domain: str,
    write_requested: bool,
) -> str:
    warn_html = (
        '<div class="warn">'
        "<strong>Developer (write) warning:</strong> Allows file edits on branch "
        "<code>ai-dev</code>, running tests/lint, git commits, agent control, and "
        "service restarts (blocked from secrets, keys, DB, and auth code)."
        "</div>"
    )
    write_note = (
        "Requested by client."
        if write_requested
        else "Optional elevated access — leave Read only unless needed."
    )
    body = (
        f"<h1>Authorize {html.escape(client_name)}</h1>"
        "<p>Choose the level of access to grant this connector:</p>"
        '<div class="meta">'
        f"<div><span>Client</span><strong>{html.escape(client_name)}</strong></div>"
        f"<div><span>Redirect domain</span><strong>{html.escape(redirect_domain)}</strong></div>"
        "</div>"
        f'<form method="post" action="{html.escape(action_url, quote=True)}">'
        f'<input type="hidden" name="req" value="{html.escape(req_id, quote=True)}"/>'
        f'<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}"/>'
        '<label class="option">'
        '<input type="radio" name="access_mode" value="read_only" checked/>'
        "<div>"
        '<div class="option-title">Read only — 17 tools</div>'
        '<div class="option-desc">Inspect system, agents, runs, logs, providers, and tools.</div>'
        "</div></label>"
        '<label class="option">'
        '<input type="radio" name="access_mode" value="write"/>'
        "<div>"
        '<div class="option-title">Read + Developer (write) — 36 tools</div>'
        f'<div class="option-desc">Full inspection plus dev tools. {html.escape(write_note)}</div>'
        "</div></label>"
        f"{warn_html}"
        '<div class="actions">'
        '<button type="submit" name="decision" value="deny" class="btn btn-secondary">Deny</button>'
        '<button type="submit" name="decision" value="approve" class="btn btn-primary">'
        "Approve</button>"
        "</div></form>"
    )
    return _shell("Authorize", body)


def connected_page(*, client_name: str, redirect_url: str) -> str:
    safe_url = html.escape(redirect_url, quote=True)
    extra_head = f'<meta http-equiv="refresh" content="1;url={safe_url}">'
    body = (
        "<h1>Connected, returning to Claude</h1>"
        f"<p>Authorization for <strong>{html.escape(client_name)}</strong> succeeded. "
        "Redirecting you back automatically…</p>"
        f'<a class="btn btn-primary btn-full" href="{safe_url}">Continue</a>'
    )
    return _shell("Connected", body, extra_head=extra_head)


def error_page(*, title: str, message: str) -> str:
    body = (
        f"<h1>{html.escape(title)}</h1>"
        f'<div class="err" role="alert">{html.escape(message)}</div>'
        "<p>Close this tab and restart the connection from Claude.</p>"
    )
    return _shell(title, body)
