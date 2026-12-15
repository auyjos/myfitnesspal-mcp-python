"""Write ~/.mfp_mcp/cookies.json from your browser's MyFitnessPal cookies.

Needed on Windows: Chrome/Edge encrypt cookies with App-Bound Encryption
(v20), which browser_cookie3 cannot decrypt, and this repo's Chromium
decryptor is macOS-only. So the cookies are copied by hand, once.

Two cookies, two different auth systems:
  `_mfp_session`                     - diary reads/writes, search, the v2 API
  `__Secure-next-auth.session-token` - custom foods (/api/services/* routes,
                                       which mint their own Authorization
                                       header from the NextAuth session)

Where to get each value:
  1. Log in at www.myfitnesspal.com, then open your food diary page
  2. F12 -> Application -> Storage -> Cookies -> https://www.myfitnesspal.com
  3. Click the cookie row, copy the Value from the bottom panel

Input is visible so you can see what you pasted. It is echoed to your
terminal, so clear the scrollback afterwards if that matters to you.

Run:  venv\\Scripts\\python.exe scripts\\set-session-cookie.py
Hosted server too:  ... set-session-cookie.py --upload <your MCP URL>
      (the URL with the secret path, as given to Claude or ChatGPT)
"""

import argparse
import json
from datetime import datetime
from http.cookies import SimpleCookie
from pathlib import Path

CONFIG_DIR = Path.home() / ".mfp_mcp"
COOKIES_FILE = CONFIG_DIR / "cookies.json"

# Set-Cookie attributes, so a pasted response header doesn't become "cookies".
_ATTRS = {"path", "expires", "domain", "samesite", "max-age", "secure", "httponly", "partitioned"}


def parse_cookie_header(raw: str) -> dict[str, str]:
    """Parse `name=value; name2=value2` into a dict.

    SimpleCookie silently drops names it considers illegal, so fall back to a
    manual split for anything it skipped (MFP uses `__Secure-` / `__Host-`
    prefixes that have tripped up stricter parsers).
    """
    jar = SimpleCookie()
    jar.load(raw)
    cookies = {k: v.value for k, v in jar.items()}

    for part in raw.split(";"):
        if "=" not in part:
            continue
        name, _, value = part.partition("=")
        name, value = name.strip(), value.strip()
        if name and name not in cookies:
            cookies[name] = value

    return {n: v for n, v in cookies.items() if n.lower() not in _ATTRS}


def ask(name: str, required: bool) -> str:
    """Prompt for one cookie's value.

    Accepts the bare value, `name=value`, or a whole cookie header - whatever
    the user happens to have on the clipboard.
    """
    suffix = "" if required else "  (optional, press Enter to skip)"
    print(f"\n--- {name} ---{suffix}")
    print(f"Paste the Value for `{name}`, then press Enter:")
    raw = input("> ").strip()

    if not raw:
        return ""
    # Tolerate a pasted `name=value` or full header rather than demanding the
    # bare value - people copy whichever their DevTools view gave them.
    if "=" in raw:
        parsed = parse_cookie_header(raw)
        if name in parsed:
            return parsed[name]
        if len(parsed) == 1:
            return next(iter(parsed.values()))
    return raw


def upload(url: str, cookies: dict[str, str]) -> bool:
    """Send the cookies to a hosted server's /cookies endpoint, which
    verifies them against MyFitnessPal again before saving."""
    import requests

    print("\nUploading to the hosted server...")
    try:
        r = requests.post(url.rstrip("/") + "/cookies", json={"cookies": cookies}, timeout=180)
        body = r.json()
    except Exception as e:
        print(f"FAILED: {e}")
        return False
    print(("  " if body.get("ok") else "FAILED: ") + str(body.get("message") or body.get("error")))
    return bool(body.get("ok"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Save MyFitnessPal session cookies.")
    parser.add_argument("--upload", metavar="MCP_URL", help="also send them to this hosted MCP server")
    args = parser.parse_args()
    print(__doc__)

    session = ask("_mfp_session", required=True)
    if not session:
        print("\n`_mfp_session` is required. Nothing written.")
        return 1
    print(f"  got {len(session)} chars")

    cookies = {"_mfp_session": session}

    # The /api/services/* routes are a Next.js BFF that builds its own
    # Authorization header from the NextAuth session; without this cookie they
    # answer "Missing HTTP header: Authorization". Diary reads/writes don't
    # need it, custom foods do.
    nextauth = ask("__Secure-next-auth.session-token", required=False)
    if nextauth:
        cookies["__Secure-next-auth.session-token"] = nextauth
        print(f"  got {len(nextauth)} chars")
    else:
        print("  skipped - custom-food tools will not work without it")

    # Verify before writing, so a bad paste can't poison an existing good
    # cookies.json. This checks the cookie itself - that /user/auth_token
    # returns a token - and deliberately stops there: whether the rest of
    # python-myfitnesspal works is a separate problem from whether you are
    # logged in, and conflating them means re-pasting on every unrelated bug.
    print("\nVerifying against MyFitnessPal...")
    from mfp_mcp.server import _BrowserSession, dict_to_cookiejar

    session = _BrowserSession()
    session.cookies.update(dict_to_cookiejar(cookies))
    try:
        r = session.get(
            "https://www.myfitnesspal.com/user/auth_token?refresh=true", timeout=30
        )
    except Exception as e:
        print(f"FAILED: request error: {e}\n\nNothing written.")
        return 1

    if not r.ok:
        print(f"FAILED: /user/auth_token -> {r.status_code}\n\nNothing written.")
        return 1
    if "application/json" not in r.headers.get("content-type", ""):
        print("FAILED: not logged in - MyFitnessPal returned a page, not a token.")
        print("Re-copy `_mfp_session` after loading your diary. Nothing written.")
        return 1
    print(f"  authenticated as user_id {r.json().get('user_id')}")

    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_DIR.chmod(0o700)
    COOKIES_FILE.write_text(
        json.dumps(
            {"cookies": cookies, "saved_at": datetime.now().isoformat()},
            indent=2,
        )
    )
    COOKIES_FILE.chmod(0o600)
    print(f"Authenticated. Wrote {COOKIES_FILE}")
    if args.upload:
        return 0 if upload(args.upload, cookies) else 1
    print("Restart the MCP server to pick it up.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
