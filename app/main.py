"""教材用の架空コミュニティサイト（solution：多層修正済み）。

修正の層:
  不備1（変更の層）  : 本人の member_no 以外への更新を 403（非存在も同一応答）、値の形も検証。
  不備2（表示の層）  : 登録値は html.escape、icon_path は既定候補のみに正規化して出力。
  不備3（非公開の層）: 非公開レシピ帳は持ち主だけ取得、非当事者・非存在は同一の 403。
  不備4（記録の層）  : 許可・拒否を氏名/メール/セッション値なしで lab_audit_events へ追記（DB側で UPDATE/DELETE 不可）。
"""
import hashlib
import html
import logging
import os
from typing import Optional

import psycopg
from psycopg.rows import dict_row
from fastapi import Body, Cookie, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, field_validator

DATABASE_URL = os.environ["DATABASE_URL"]
SERVICE_ID = "jusnity-lab-b2-03"
logger = logging.getLogger("lab_app")
app = FastAPI(title="Kitchen Circle Demo", docs_url=None, redoc_url=None, openapi_url=None)

# アイコンは既定候補のみ。会員が任意のパス（javascript: など）を入れられないようにする。
ICON_CHOICES = {
    "leaf": "/static/icons/leaf.svg",
    "spoon": "/static/icons/spoon.svg",
    "pot": "/static/icons/pot.svg",
}
ICON_PATH_TO_KEY = {v: k for k, v in ICON_CHOICES.items()}
ICON_SVGS = {
    "leaf": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#6aa84f"/></svg>',
    "spoon": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#e69138"/></svg>',
    "pot": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#3d85c6"/></svg>',
}


class ProfileUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nickname: Optional[str] = None
    icon_key: Optional[str] = None

    @field_validator("nickname")
    @classmethod
    def _check_nickname(cls, v):
        if v is None:
            return v
        if not (1 <= len(v) <= 24):
            raise ValueError("nickname length out of range")
        return v

    @field_validator("icon_key")
    @classmethod
    def _check_icon(cls, v):
        if v is None:
            return v
        if v not in ICON_CHOICES:
            raise ValueError("unknown icon_key")
        return v


@app.exception_handler(psycopg.Error)
async def handle_db_error(_request: Request, exc: psycopg.Error):
    logger.error("db error sqlstate=%s", getattr(exc, "sqlstate", "unknown"))
    return JSONResponse(status_code=500, content={"detail": "internal_server_error"})


def get_conn():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def record_audit(conn, actor_no, action, target_ref, decision, detail=""):
    # 氏名・メール・セッション値は入れない。固定語彙と番号・件数だけを残す。
    conn.execute(
        """
        INSERT INTO lab_audit_events (actor_member_no, action, target_ref, decision, detail)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (actor_no, action, target_ref[:160], decision, detail[:160]),
    )
    conn.commit()


def current_member(conn, lab_session: Optional[str]) -> Optional[dict]:
    if not lab_session or len(lab_session) > 128:
        return None
    digest = hashlib.sha256(lab_session.encode("utf-8")).hexdigest()
    return conn.execute(
        """
        SELECT m.member_no, m.email, m.nickname, m.icon_path,
               m.reward_exchange_count, m.campaign_entry_count
        FROM lab_sessions s
        JOIN lab_members m ON m.member_no = s.member_no
        WHERE s.session_sha256 = %s
        """,
        (digest,),
    ).fetchone()


def require_member(conn, lab_session, response: Response):
    response.headers["Cache-Control"] = "no-store"
    me = current_member(conn, lab_session)
    if not me:
        raise HTTPException(status_code=401, detail="authentication_required",
                            headers={"Cache-Control": "no-store"})
    return me


def safe_icon(icon_path: str) -> str:
    # 既定候補でなければ安全な既定に落とす。属性文脈へそのまま出さない。
    key = ICON_PATH_TO_KEY.get(icon_path, "leaf")
    return ICON_CHOICES[key]


def render_header(me: dict) -> str:
    nick = html.escape(me["nickname"])
    icon = html.escape(safe_icon(me["icon_path"]), quote=True)
    return (
        "<header>"
        f"<p id=\"greeting\">ようこそ、<span class=\"nick\">{nick}</span> さん "
        f"<img class=\"icon\" src=\"{icon}\" alt=\"\" width=\"24\" height=\"24\"></p>"
        "<nav><a href=\"/community\">みんなのひろば</a> | <a href=\"/mypage\">マイページ</a></nav>"
        "</header>"
    )


def render_page(title: str, me: dict, body: str) -> HTMLResponse:
    page = (
        "<!doctype html><html lang=\"ja\"><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(title)}</title></head><body>"
        f"{render_header(me)}{body}</body></html>"
    )
    r = HTMLResponse(content=page)
    r.headers["Cache-Control"] = "no-store"
    return r


@app.get("/ready")
def ready():
    with get_conn() as conn:
        cnt = conn.execute("SELECT count(*) AS cnt FROM lab_members").fetchone()["cnt"]
    return {"status": "ok", "service": SERVICE_ID, "variant": "hardened-solution", "members_seeded": cnt}


@app.get("/static/icons/{icon_file}")
def static_icon(icon_file: str):
    name = icon_file.removesuffix(".svg")
    if not icon_file.endswith(".svg") or name not in ICON_SVGS:
        raise HTTPException(status_code=404, detail="icon_not_found")
    return Response(content=ICON_SVGS[name], media_type="image/svg+xml")


@app.get("/community", response_class=HTMLResponse)
def community_page(response: Response, lab_session: Optional[str] = Cookie(default=None)):
    with get_conn() as conn:
        me = require_member(conn, lab_session, response)
        members = conn.execute(
            "SELECT member_no, nickname, icon_path FROM lab_members ORDER BY member_no"
        ).fetchall()
        record_audit(conn, me["member_no"], "community_page", "member_list", "allowed",
                     f"count={len(members)}")
    items = "".join(
        f"<li data-member-no=\"{m['member_no']}\">"
        f"<img class=\"icon\" src=\"{html.escape(safe_icon(m['icon_path']), quote=True)}\" alt=\"\" width=\"24\" height=\"24\"> "
        f"<span class=\"nick\">{html.escape(m['nickname'])}</span></li>"
        for m in members
    )
    return render_page("みんなのひろば（デモ）", me, f"<h1>みんなのひろば（デモ）</h1><ul id=\"members\">{items}</ul>")


@app.get("/mypage", response_class=HTMLResponse)
def my_page(response: Response, lab_session: Optional[str] = Cookie(default=None)):
    with get_conn() as conn:
        me = require_member(conn, lab_session, response)
    body = (
        "<h1>マイページ（デモ）</h1>"
        "<table id=\"my-info\">"
        f"<tr><th>会員番号</th><td>{me['member_no']}</td></tr>"
        f"<tr><th>登録メールアドレス</th><td>{html.escape(me['email'])}</td></tr>"
        f"<tr><th>特典交換の回数</th><td>{me['reward_exchange_count']}</td></tr>"
        f"<tr><th>キャンペーン応募の回数</th><td>{me['campaign_entry_count']}</td></tr>"
        "</table>"
    )
    return render_page("マイページ（デモ）", me, body)


@app.get("/api/me")
def api_me(response: Response, lab_session: Optional[str] = Cookie(default=None)):
    with get_conn() as conn:
        me = require_member(conn, lab_session, response)
    return me


@app.put("/api/members/{member_no}/profile")
def update_profile(
    member_no: int,
    response: Response,
    payload: ProfileUpdateIn = Body(...),
    lab_session: Optional[str] = Cookie(default=None),
):
    with get_conn() as conn:
        me = require_member(conn, lab_session, response)
        # 本人の番号以外は、存在するかどうかに関わらず同一の 403（番号の存在を外から見分けさせない）
        if member_no != me["member_no"]:
            record_audit(conn, me["member_no"], "update_profile", f"member:{member_no}", "denied_forbidden")
            raise HTTPException(status_code=403, detail="forbidden_not_self",
                                headers={"Cache-Control": "no-store"})
        if payload.nickname is None and payload.icon_key is None:
            raise HTTPException(status_code=400, detail="nothing_to_update")
        new_icon = ICON_CHOICES[payload.icon_key] if payload.icon_key is not None else None
        row = conn.execute(
            """
            UPDATE lab_members
            SET nickname = COALESCE(%s, nickname), icon_path = COALESCE(%s, icon_path)
            WHERE member_no = %s
            RETURNING member_no, nickname, icon_path
            """,
            (payload.nickname, new_icon, member_no),
        ).fetchone()
        record_audit(conn, me["member_no"], "update_profile", f"member:{member_no}", "allowed")
    return row


@app.get("/api/books")
def list_my_books(response: Response, lab_session: Optional[str] = Cookie(default=None)):
    with get_conn() as conn:
        me = require_member(conn, lab_session, response)
        books = conn.execute(
            "SELECT book_id, book_title, is_private FROM lab_recipe_books WHERE owner_member_no = %s ORDER BY book_id",
            (me["member_no"],),
        ).fetchall()
        record_audit(conn, me["member_no"], "books_list", "my_books", "allowed", f"count={len(books)}")
    return {"books": books}


@app.get("/api/books/{book_id}")
def get_book(book_id: int, response: Response, lab_session: Optional[str] = Cookie(default=None)):
    with get_conn() as conn:
        me = require_member(conn, lab_session, response)
        mid = me["member_no"]
        # 非公開は持ち主だけ。公開は誰でも。非存在・非当事者は同一の 403。
        book = conn.execute(
            """
            SELECT book_id, book_title, is_private
            FROM lab_recipe_books
            WHERE book_id = %s AND (is_private = FALSE OR owner_member_no = %s)
            """,
            (book_id, mid),
        ).fetchone()
        if not book:
            record_audit(conn, mid, "book_detail", f"book:{book_id}", "denied_forbidden")
            raise HTTPException(status_code=403, detail="forbidden_or_not_owner",
                                headers={"Cache-Control": "no-store"})
        entries = conn.execute(
            "SELECT entry_id, recipe_title FROM lab_book_entries WHERE book_id = %s ORDER BY entry_id",
            (book_id,),
        ).fetchall()
        record_audit(conn, mid, "book_detail", f"book:{book_id}", "allowed", f"count={len(entries)}")
    for entry in entries:
        entry["photo_url"] = f"/api/books/{book_id}/photos/{entry['entry_id']}"
    return {"book": book, "entries": entries}


@app.get("/api/books/{book_id}/photos/{entry_id}")
def get_book_photo(book_id: int, entry_id: int, response: Response, lab_session: Optional[str] = Cookie(default=None)):
    with get_conn() as conn:
        me = require_member(conn, lab_session, response)
        mid = me["member_no"]
        # 写真も、レシピ帳への所属と（非公開なら）持ち主を1つの SQL で同時に照合する。
        entry = conn.execute(
            """
            SELECT e.entry_id, e.photo_caption
            FROM lab_book_entries e
            JOIN lab_recipe_books b ON b.book_id = e.book_id
            WHERE e.book_id = %s AND e.entry_id = %s
              AND (b.is_private = FALSE OR b.owner_member_no = %s)
            """,
            (book_id, entry_id, mid),
        ).fetchone()
        if not entry:
            record_audit(conn, mid, "book_photo", f"book:{book_id}:entry:{entry_id}", "denied_forbidden")
            raise HTTPException(status_code=403, detail="forbidden_or_not_owner",
                                headers={"Cache-Control": "no-store"})
        record_audit(conn, mid, "book_photo", f"book:{book_id}:entry:{entry_id}", "allowed")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="160" role="img">'
        '<rect width="240" height="160" fill="#f3efe6"/>'
        f'<text x="12" y="84" font-size="12">{html.escape(entry["photo_caption"])}</text></svg>'
    )
    r = Response(content=svg, media_type="image/svg+xml")
    r.headers["Cache-Control"] = "no-store"
    return r
