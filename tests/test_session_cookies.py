"""
The session must outlive the server process.

MyFitnessPal re-issues `_mfp_session` on every response; the server used to
keep the new value in memory only, so a restart (or a Railway redeploy) went
back to the stale copy in cookies.json. Rotated auth cookies are now written
back, but only once the session is known to be logged in.
"""

import requests
from starlette.testclient import TestClient

from mfp_mcp import server


def _use_tmp_cookie_file(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(server, "COOKIES_FILE", tmp_path / "cookies.json")


def _jar(**cookies):
    jar = requests.cookies.RequestsCookieJar()
    for name, value in cookies.items():
        jar.set(name, value, domain=".myfitnesspal.com")
    return jar


def test_rotated_session_is_saved_and_other_cookies_kept(tmp_path, monkeypatch):
    _use_tmp_cookie_file(tmp_path, monkeypatch)
    server.save_cookies({"_mfp_session": "old", "known_user": "1"})

    server._persist_auth_cookies(_jar(_mfp_session="new", __cf_bm="x"))

    assert server.load_cookies() == {"_mfp_session": "new", "known_user": "1"}


def test_jar_without_session_never_overwrites(tmp_path, monkeypatch):
    _use_tmp_cookie_file(tmp_path, monkeypatch)
    server.save_cookies({"_mfp_session": "good"})

    server._persist_auth_cookies(_jar(__cf_bm="x"))

    assert server.load_cookies() == {"_mfp_session": "good"}


def test_old_cookies_still_load(tmp_path, monkeypatch):
    _use_tmp_cookie_file(tmp_path, monkeypatch)
    (tmp_path / "cookies.json").write_text(
        '{"cookies": {"_mfp_session": "s"}, "saved_at": "2020-01-01T00:00:00"}'
    )
    assert server.load_cookies() == {"_mfp_session": "s"}


def _post(json_body):
    client = TestClient(server.mcp.streamable_http_app())
    return client.post(server.HTTP_PATH.rstrip("/") + "/cookies", json=json_body)


def test_upload_saves_only_verified_cookies(monkeypatch):
    seen = []

    def fake_verify(cookies, source):
        seen.append(cookies)
        return "Successfully extracted and verified" if cookies["_mfp_session"] == "ok" else "verification failed"

    monkeypatch.setattr(server, "_verify_cookies_and_format", fake_verify)

    good = _post({"cookies": {"_mfp_session": "ok"}})
    bad = _post({"cookies": {"_mfp_session": "dead"}})
    malformed = _post({"_mfp_session": "ok"})

    assert (good.status_code, good.json()["ok"]) == (200, True)
    assert (bad.status_code, bad.json()["ok"]) == (422, False)
    assert malformed.status_code == 400
    assert seen == [{"_mfp_session": "ok"}, {"_mfp_session": "dead"}]


def test_keepalive_reports_a_dead_session(monkeypatch):
    client = TestClient(server.mcp.streamable_http_app())
    url = server.HTTP_PATH.rstrip("/") + "/keepalive"

    monkeypatch.setattr(server, "get_mfp_client", lambda: object())
    assert client.get(url).status_code == 200

    def dead():
        raise RuntimeError("All authentication methods failed")

    monkeypatch.setattr(server, "get_mfp_client", dead)
    assert client.get(url).status_code == 503


def test_parallel_requests_saving_cookies_do_not_collide(tmp_path, monkeypatch):
    # established_unit fetches diary days on a thread pool; every response
    # rotates _mfp_session, so saves run concurrently. They used to share one
    # temp file and fail the user's request.
    from concurrent.futures import ThreadPoolExecutor

    _use_tmp_cookie_file(tmp_path, monkeypatch)
    jars = [_jar(_mfp_session=f"v{i}") for i in range(40)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(server._persist_auth_cookies, jars))

    assert server.load_cookies()["_mfp_session"].startswith("v")


class _RotatingAdapter(requests.adapters.BaseAdapter):
    def send(self, request, **kwargs):
        response = requests.Response()
        response.status_code = 200
        response.headers["Set-Cookie"] = "_mfp_session=rotated; path=/"
        response.request = request
        response.url = request.url
        return response

    def close(self):
        pass


def test_a_failed_cookie_save_never_fails_the_request(monkeypatch):
    def broken_save(cookies):
        raise OSError("disk full")

    monkeypatch.setattr(server, "save_cookies", broken_save)
    monkeypatch.setattr(server, "load_cookies", lambda: {})
    session = server._BrowserSession()
    session.mount("https://", _RotatingAdapter())
    session.cookies.set("_mfp_session", "live", domain=".myfitnesspal.com")
    session.persist_cookies = True

    assert session.get("https://www.myfitnesspal.com/food/diary").status_code == 200
