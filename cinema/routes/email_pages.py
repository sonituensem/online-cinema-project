from secrets import token_urlsafe
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/accounts/email/{purpose}", include_in_schema=False)
def email_form(purpose: Literal["activate", "reset-password"]) -> HTMLResponse:
    reset = purpose == "reset-password"
    title = "Reset your password" if reset else "Activate your account"
    field = (
        '<label>New password <input id="password" type="password" required autocomplete="new-password"></label>'
        if reset else ""
    )
    nonce = token_urlsafe(18)
    return HTMLResponse(f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{title}</title></head>
<body>
  <main>
    <h1>{title}</h1>
    <form>{field}<button>{title}</button></form>
    <p role="status"></p>
  </main>
  <script nonce="{nonce}">
    const params = new URLSearchParams(location.hash.slice(1));
    history.replaceState(null, "", location.pathname);
    const form = document.querySelector("form");
    const status = document.querySelector('[role="status"]');
    form.addEventListener("submit", async (event) => {{
      event.preventDefault();
      const body = {{token: params.get("token")}};
      const password = document.getElementById("password");
      if (password) body.new_password = password.value;
      try {{
        const response = await fetch("/accounts/{purpose}", {{
          method: "POST", headers: {{"Content-Type": "application/json"}}, body: JSON.stringify(body)
        }});
        if (response.ok) {{
          status.textContent = "Done. You can now sign in.";
          form.remove();
        }} else {{
          const error = await response.json();
          status.textContent = typeof error.detail === "string" ? error.detail : "Check the link and try again.";
        }}
      }} catch {{
        status.textContent = "Could not reach the server. Try again.";
      }}
    }});
  </script>
</body></html>""", headers={
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": (
            f"default-src 'none'; script-src 'nonce-{nonce}'; connect-src 'self'; "
            "form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
        ),
    })
