"""
Diary-entry removal must go through the v2 API.

The diary page's legacy `/food/remove/<id>` link 302s to /account/login for
an API session, which the old code read as success - entries "removed" but
still there on reload. Removal by a diary-page (legacy numeric) id must
resolve it to the v2 UUID and DELETE that.
"""

import json

from mfp_mcp import server

UUID = "1b6c6e7b-91ca-4461-940c-3d7ee1cb0e63"


class _Resp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = json.dumps(self._payload)

    def json(self):
        return self._payload


class _Session:
    def __init__(self):
        self.deleted = []

    def get(self, url, **kwargs):
        assert url.endswith("/v2/diary/1000985605651"), url
        return _Resp(200, {"item": {"id": UUID, "type": "food_entry"}})

    def delete(self, url, **kwargs):
        self.deleted.append(url)
        return _Resp(204)

    def request(self, method, url, **kwargs):
        raise AssertionError(f"legacy endpoint hit: {method} {url}")


class _Client:
    def __init__(self):
        self.session = _Session()
        self.access_token = "t"
        self.user_id = "999"


def test_legacy_id_resolves_to_v2_uuid():
    client = _Client()
    server.remove_diary_entry_v2(client, "1000985605651")
    assert client.session.deleted == [f"{server.MFP_API_BASE}/v2/diary/{UUID}"]


def test_uuid_deletes_directly():
    client = _Client()
    server.remove_diary_entry_v2(client, UUID)
    assert client.session.deleted == [f"{server.MFP_API_BASE}/v2/diary/{UUID}"]
