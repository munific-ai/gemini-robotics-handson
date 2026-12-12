"""払い出しアプリのテスト (メモリ保存で、ネットワーク不要)。"""

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

os.environ["ISSUER_NO_AUTOCREATE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def client(monkeypatch):
    for k, v in {"PASSCODE": "Robot2026", "ADMIN_TOKEN": "adm", "POOL_START": "1", "POOL_END": "5",
                 "RESERVED": "2,4", "HANDOUT_URL": "https://example.com/h", "RATE_LIMIT": "1000"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("CLAIM_OPEN", raising=False)
    return TestClient(main.create_app(main.MemoryStore()))


def claim(c, email, pw="Robot2026"):
    return c.post("/api/claim", json={"email": email, "passcode": pw})


def test_fifo_skips_reserved_and_is_idempotent(client):
    a = claim(client, "a@example.com").json()
    b = claim(client, "b@example.com").json()
    c = claim(client, "c@example.com").json()
    assert [a["account"], b["account"], c["account"]] == ["user001@example.com", "user003@example.com", "user005@example.com"]
    again = claim(client, "  A@Example.COM ").json()
    assert again["account"] == a["account"] and again["new"] is False
    assert a["handout_url"] == "https://example.com/h"


def test_exhausted(client):
    for e in ["a@x.jp", "b@x.jp", "c@x.jp"]:
        assert claim(client, e).status_code == 200
    r = claim(client, "d@x.jp")
    assert r.status_code == 409 and "スタッフ" in r.json()["detail"]
    assert claim(client, "a@x.jp").status_code == 200  # 払い出し済みの人は在庫切れ後も再表示できる


def test_passcode_normalized_and_checked(client):
    assert claim(client, "a@x.jp", "ｒｏｂｏｔ２０２６ ").status_code == 200  # 全角・大文字小文字・空白は無視
    assert claim(client, "b@x.jp", "wrong").status_code == 403


def test_invalid_email(client):
    for e in ["", "abc", "a@b", "a b@c.jp"]:
        assert claim(client, e).status_code == 400


def test_closed(client, monkeypatch):
    monkeypatch.setenv("CLAIM_OPEN", "false")
    assert claim(client, "a@x.jp").status_code == 403
    assert client.get("/api/config").json()["open"] is False


def test_no_passcode_configured_rejects(client, monkeypatch):
    monkeypatch.setenv("PASSCODE", "")
    assert claim(client, "a@x.jp", "").status_code == 403


def test_concurrent_claims_unique(monkeypatch):
    monkeypatch.setenv("PASSCODE", "p")
    monkeypatch.setenv("POOL_END", "200")
    monkeypatch.setenv("RESERVED", "")
    monkeypatch.setenv("RATE_LIMIT", "1000")
    c = TestClient(main.create_app(main.MemoryStore()))
    emails = [f"u{i}@x.jp" for i in range(100)] * 2  # 同じ人が 2 回押しても 1 つ
    with ThreadPoolExecutor(16) as ex:
        res = list(ex.map(lambda e: (e, claim(c, e, "p").json()["account"]), emails))
    by_email = {}
    for e, a in res:
        by_email.setdefault(e, set()).add(a)
    assert all(len(v) == 1 for v in by_email.values())
    assert len({next(iter(v)) for v in by_email.values()}) == 100


def test_admin_csv_requires_token(client):
    claim(client, "a@x.jp")
    assert client.get("/admin/claims.csv").status_code == 403
    assert client.get("/admin/claims.csv", headers={"x-admin-token": "bad"}).status_code == 403
    r = client.get("/admin/claims.csv?token=adm")
    assert r.status_code == 200 and "user001@example.com,a@x.jp" in r.text
    assert client.get("/admin/stats", headers={"x-admin-token": "adm"}).json()["claimed"] == 1


def test_rate_limit(monkeypatch):
    monkeypatch.setenv("PASSCODE", "p")
    monkeypatch.setenv("RATE_LIMIT", "3")
    c = TestClient(main.create_app(main.MemoryStore()))
    codes = [claim(c, f"u{i}@x.jp", "p").status_code for i in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_index_and_souvenir_not_ready(client, monkeypatch):
    monkeypatch.delenv("SOUVENIR_URI", raising=False)
    assert "アカウント" in client.get("/").text
    assert client.get("/souvenir").status_code == 404


def reissue(c, email, account, pw="Robot2026"):
    return c.post("/api/reissue", json={"email": email, "passcode": pw, "account": account, "reason": "phone"})


def test_reissue_keeps_old_reserved_and_skips_reserved(client):
    a = claim(client, "a@x.jp").json()                    # user001
    b = claim(client, "b@x.jp").json()                    # user003
    r = reissue(client, "a@x.jp", a["account"]).json()     # user001 は使わずに確保済みのまま → user005
    assert r["account"] == "user005@example.com" and r["new"] is True and r["abandoned"] == ["user001@example.com"]
    assert claim(client, "a@x.jp").json()["account"] == "user005@example.com"  # 以後は新しいほうを返す
    assert b["account"] == "user003@example.com"
    assert claim(client, "c@x.jp").status_code == 409        # 1・3・5 が埋まり、2・4 は予約 → 在庫切れ (1 は戻さない)
    csv = client.get("/admin/claims.csv?token=adm").text
    assert "user001@example.com,a@x.jp" in csv and ",abandoned,phone" in csv and "user005@example.com,a@x.jp" in csv
    assert client.get("/admin/stats", headers={"x-admin-token": "adm"}).json()["abandoned"] == 1


def test_reissue_double_click_is_idempotent(client):
    a = claim(client, "a@x.jp").json()
    first = reissue(client, "a@x.jp", a["account"]).json()
    again = reissue(client, "a@x.jp", a["account"]).json() # 古いアカウントでもう一度押しても、増えない
    assert again["account"] == first["account"] and again["new"] is False


def test_reissue_errors(client, monkeypatch):
    assert reissue(client, "nobody@x.jp", "user001@example.com").status_code == 404
    a = claim(client, "a@x.jp").json()
    assert reissue(client, "a@x.jp", a["account"], pw="wrong").status_code == 403
    monkeypatch.setenv("MAX_REISSUE", "1")
    cur = reissue(client, "a@x.jp", a["account"]).json()["account"]
    r = reissue(client, "a@x.jp", cur)
    assert r.status_code == 409 and "上限" in r.json()["detail"]
