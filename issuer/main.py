"""ハンズオン用アカウントの払い出しアプリ (Cloud Run + Firestore)。

参加者がメールアドレスと合言葉を入れると、userNNN@example.com を先着順 (FIFO) で 1 つ払い出す。
- 同じメールアドレスなら、何度入れても同じアカウントを返す (Firestore のトランザクションで二重払い出しを防ぐ)
- ログインで電話番号の確認を求められたアカウントは、参加者が「取り直し」で別のアカウントに替えられる。
  使えなかったアカウントは払い出し済みのまま (番号は戻さない) 、claims の abandoned に残す (1 人 MAX_REISSUE 回まで)
- パスワードは持たない (スライドで案内する)
- 終了後も /souvenir でお土産の ZIP を配れる

環境変数
  PASSCODE       合言葉 (必須。全角・半角・大文字小文字の違いは無視する)
  ADMIN_TOKEN    管理用トークン (/admin/claims.csv)
  POOL_START / POOL_END   払い出す番号の範囲 (既定 1〜245)
  RESERVED       払い出さない番号 (例 "1,2,246-249")
  DOMAIN         既定 example.com
  HANDOUT_URL    手順書の URL
  CLAIM_OPEN     "false" で受付を締め切る
  SOUVENIR_URI   お土産 ZIP の gs:// URI
  STORE          "memory" でメモリ保存 (ローカル確認用)
  MAX_REISSUE    1 人が取り直せる回数 (既定 3)
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import os
import re
import threading
import time
import unicodedata
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

HERE = Path(__file__).parent
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def parse_numbers(spec: str) -> set[int]:
    out: set[int] = set()
    for part in filter(None, (p.strip() for p in spec.split(","))):
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        else:
            out.add(int(part))
    return out


def norm_email(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").strip().lower()


def norm_pass(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").strip().lower()


class Exhausted(Exception):
    pass


class NotClaimed(Exception):
    pass


class TooMany(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def reissued(rec: dict, current: str, pool: "Pool", n: int, reason: str) -> dict:
    """rec のアカウントを使えなかったものとして abandoned に移し、番号 n に替えた新しいレコードを返す。"""
    gone = {"no": rec["no"], "account": rec["account"], "reason": reason, "at": now()}
    return {**rec, "no": n, "account": pool.account(n), "claimed_at": now(), "abandoned": [*rec.get("abandoned", []), gone]}


class Pool:
    def __init__(self, start: int, end: int, reserved: set[int], domain: str):
        self.start, self.end, self.reserved, self.domain = start, end, reserved, domain

    def next_from(self, n: int) -> int:
        """n 以降で払い出せる最初の番号。尽きたら Exhausted。"""
        n = max(n, self.start)
        while n in self.reserved:
            n += 1
        if n > self.end:
            raise Exhausted
        return n

    def account(self, n: int) -> str:
        return f"user{n:03d}@{self.domain}"


# ---------- 保存先 ----------

class MemoryStore:
    """テストとローカル確認用。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.claims: dict[str, dict] = {}
        self.next = 0

    def claim(self, email: str, pool: Pool) -> tuple[dict, bool]:
        key = hashlib.sha256(email.encode()).hexdigest()
        with self.lock:
            if key in self.claims:
                return self.claims[key], False
            n = pool.next_from(self.next)
            rec = {"email": email, "no": n, "account": pool.account(n), "claimed_at": now()}
            self.claims[key] = rec
            self.next = n + 1
            return rec, True

    def reissue(self, email: str, current: str, pool: Pool, reason: str, limit: int) -> tuple[dict, bool]:
        key = hashlib.sha256(email.encode()).hexdigest()
        with self.lock:
            rec = self.claims.get(key)
            if rec is None:
                raise NotClaimed
            if rec["account"] != current:  # 二度押しなど: すでに取り直してあれば、今のアカウントを返す
                return rec, False
            if len(rec.get("abandoned", [])) >= limit:
                raise TooMany
            n = pool.next_from(self.next)
            self.claims[key] = rec = reissued(rec, current, pool, n, reason)
            self.next = n + 1
            return rec, True

    def all(self) -> list[dict]:
        return sorted(self.claims.values(), key=lambda r: r["no"])

    def stats(self) -> dict:
        return {"claimed": len(self.claims), "next": self.next}


class FirestoreStore:
    """claims/{sha256(email)} と meta/counter をトランザクションで更新する。"""

    def __init__(self, project: str | None, database: str = "(default)"):
        from google.cloud import firestore

        self.fs = firestore
        self.db = firestore.Client(project=project, database=database)
        self.counter = self.db.collection("meta").document("counter")

    def claim(self, email: str, pool: Pool) -> tuple[dict, bool]:
        key = hashlib.sha256(email.encode()).hexdigest()
        ref = self.db.collection("claims").document(key)
        tx = self.db.transaction(max_attempts=30) # 一斉アクセスでの競合に備えて再試行を多めにする

        @self.fs.transactional
        def run(tx):
            snap = ref.get(transaction=tx)
            if snap.exists:
                return snap.to_dict(), False
            c = self.counter.get(transaction=tx)
            n = pool.next_from((c.to_dict() or {}).get("next", 0) if c.exists else 0)
            rec = {"email": email, "no": n, "account": pool.account(n), "claimed_at": now()}
            tx.set(ref, rec)
            tx.set(self.counter, {"next": n + 1}, merge=True)
            return rec, True

        return run(tx)

    def reissue(self, email: str, current: str, pool: Pool, reason: str, limit: int) -> tuple[dict, bool]:
        key = hashlib.sha256(email.encode()).hexdigest()
        ref = self.db.collection("claims").document(key)
        tx = self.db.transaction(max_attempts=30)

        @self.fs.transactional
        def run(tx):
            snap = ref.get(transaction=tx)
            if not snap.exists:
                raise NotClaimed
            rec = snap.to_dict()
            if rec["account"] != current:
                return rec, False
            if len(rec.get("abandoned", [])) >= limit:
                raise TooMany
            c = self.counter.get(transaction=tx)
            n = pool.next_from((c.to_dict() or {}).get("next", 0) if c.exists else 0)
            rec = reissued(rec, current, pool, n, reason)
            tx.set(ref, rec)
            tx.set(self.counter, {"next": n + 1}, merge=True)
            return rec, True

        return run(tx)

    def all(self) -> list[dict]:
        return sorted((d.to_dict() for d in self.db.collection("claims").stream()), key=lambda r: r["no"])

    def stats(self) -> dict:
        c = self.counter.get()
        return {"claimed": len(self.all()), "next": (c.to_dict() or {}).get("next", 0) if c.exists else 0}


# ---------- 簡易レート制限 (インスタンス内) ----------

class RateLimiter:
    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def ok(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True


# ---------- アプリ ----------

class ClaimRequest(BaseModel):
    email: str
    passcode: str


class ReissueRequest(ClaimRequest):
    account: str  # 使えなかったアカウント (今のアカウントと同じときだけ取り直す)
    reason: str = "phone"


def create_app(store=None) -> FastAPI:
    pool = Pool(int(env("POOL_START", "1")), int(env("POOL_END", "245")), parse_numbers(env("RESERVED", "")), env("DOMAIN", "example.com"))
    if store is None:
        store = MemoryStore() if env("STORE") == "memory" else FirestoreStore(env("GOOGLE_CLOUD_PROJECT") or None)
    limiter = RateLimiter(int(env("RATE_LIMIT", "10")), 60.0)
    app = FastAPI(title="ハンズオン アカウント払い出し", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.pool = store, pool

    def client_ip(request: Request) -> str:
        fwd = request.headers.get("x-forwarded-for", "")
        return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")

    def require_admin(request: Request):
        token = env("ADMIN_TOKEN")
        given = request.headers.get("x-admin-token") or request.query_params.get("token") or ""
        if not token or not hmac.compare_digest(given, token):
            raise HTTPException(403, "forbidden")

    @app.get("/")
    def index():
        return FileResponse(HERE / "static" / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/config")
    def config():
        return {
            "title": env("EVENT_TITLE", "Gemini / AI 勉強会 ハンズオン"),
            "open": env("CLAIM_OPEN", "true").lower() != "false",
            "handout_url": env("HANDOUT_URL"),
            "souvenir": bool(env("SOUVENIR_URI")),
        }

    def checked_email(req: ClaimRequest, request: Request) -> str:
        if not limiter.ok(client_ip(request)):
            raise HTTPException(429, "短時間に何度も送信されました。1 分ほど待ってからもう一度お試しください。")
        if env("CLAIM_OPEN", "true").lower() == "false":
            raise HTTPException(403, "受付は終了しました。")
        expected = norm_pass(env("PASSCODE"))
        if not expected or not hmac.compare_digest(norm_pass(req.passcode).encode(), expected.encode()):
            raise HTTPException(403, "合言葉が違います。スライドに表示している合言葉を入れてください。")
        email = norm_email(req.email)
        if not EMAIL_RE.match(email) or len(email) > 254:
            raise HTTPException(400, "メールアドレスの形式を確認してください。")
        return email

    def answer(rec: dict, new: bool) -> dict:
        return {"account": rec["account"], "no": rec["no"], "new": new, "handout_url": env("HANDOUT_URL"),
                "abandoned": [a["account"] for a in rec.get("abandoned", [])]}

    @app.post("/api/claim")
    def claim(req: ClaimRequest, request: Request):
        email = checked_email(req, request)
        try:
            rec, new = store.claim(email, pool)
        except Exhausted:
            raise HTTPException(409, "用意したアカウントがなくなりました。お近くのスタッフにお声がけください。") from None
        return answer(rec, new)

    @app.post("/api/reissue")
    def reissue(req: ReissueRequest, request: Request):
        """電話番号の確認を求められたなどで使えなかったアカウントを、別のアカウントに取り直す。"""
        email = checked_email(req, request)
        try:
            rec, new = store.reissue(email, req.account.strip().lower(), pool, req.reason[:40], int(env("MAX_REISSUE", "3")))
        except NotClaimed:
            raise HTTPException(404, "このメールアドレスでは、まだアカウントを受け取っていません。") from None
        except TooMany:
            raise HTTPException(409, "取り直しの回数の上限に達しました。お近くのスタッフにお声がけください。") from None
        except Exhausted:
            raise HTTPException(409, "用意したアカウントがなくなりました。お近くのスタッフにお声がけください。") from None
        return answer(rec, new)

    @app.get("/admin/claims.csv", dependencies=[Depends(require_admin)])
    def claims_csv():
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["no", "account", "email", "claimed_at", "status", "reason"])
        rows = []
        for r in store.all():
            rows.append([r["no"], r["account"], r["email"], r["claimed_at"], "in_use", ""])
            rows += [[a["no"], a["account"], r["email"], a["at"], "abandoned", a.get("reason", "")] for a in r.get("abandoned", [])]
        for row in sorted(rows, key=lambda x: x[0]):
            w.writerow(row)
        return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="claims.csv"'})

    @app.get("/admin/stats", dependencies=[Depends(require_admin)])
    def stats():
        s = store.stats()
        s["abandoned"] = sum(len(r.get("abandoned", [])) for r in store.all())
        return {**s, "pool": [pool.start, pool.end], "reserved": sorted(pool.reserved)}

    @app.get("/souvenir")
    def souvenir():
        uri = env("SOUVENIR_URI")
        m = re.match(r"gs://([^/]+)/(.+)", uri)
        if not m:
            raise HTTPException(404, "お土産はまだ準備中です。")
        from google.cloud import storage

        data = storage.Client().bucket(m.group(1)).blob(m.group(2)).download_as_bytes()
        name = m.group(2).rsplit("/", 1)[-1]
        return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    return app


app = create_app() if __name__ != "__main__" and env("ISSUER_NO_AUTOCREATE") != "1" else None

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(), host="0.0.0.0", port=int(env("PORT", "8080")))
