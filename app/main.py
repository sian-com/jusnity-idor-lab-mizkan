"""教材用の架空コミュニティサイト（脆弱性のある構成）。

実在のサービスの再現ではない。会員・レシピ帳・セッションはすべて架空のデータ。
"""
import hashlib
import html
import os
from typing import Any, Optional

import psycopg
from psycopg.rows import dict_row
from fastapi import Body, Cookie, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response

DATABASE_URL = os.environ["DATABASE_URL"]
SERVICE_ID = "jusnity-lab-b2-03"
app = FastAPI(title="Kitchen Circle Demo", docs_url=None, redoc_url=None, openapi_url=None)

ICON_SVGS = {
    "leaf": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#6aa84f"/></svg>',
    "spoon": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#e69138"/></svg>',
    "pot": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#3d85c6"/></svg>',
}


def get_conn():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def current_member(conn: psycopg.Connection, lab_session: Optional[str]) -> dict:
    """Cookie `lab_session` からログイン中の会員を引く。無ければ 401。"""
    if not lab_session or len(lab_session) > 128:
        raise HTTPException(status_code=401, detail="authentication_required")
    digest = hashlib.sha256(lab_session.encode("utf-8")).hexdigest()
    member = conn.execute(
        """
        SELECT m.member_no, m.email, m.nickname, m.icon_path,
               m.reward_exchange_count, m.campaign_entry_count
        FROM lab_sessions s
        JOIN lab_members m ON m.member_no = s.member_no
        WHERE s.session_sha256 = %s
        """,
        (digest,),
    ).fetchone()
    if not member:
        raise HTTPException(status_code=401, detail="authentication_required")
    return member


def render_header(me: dict) -> str:
    # 不備2（表示の層）：
    # 会員が登録したニックネームとアイコンの値を、そのまま HTML に埋め込んでいる。
    # 値の中にタグや属性が入っていると、開いた会員のブラウザでプログラムとして動く。
    return (
        "<header>"
        f"<p id=\"greeting\">ようこそ、<span class=\"nick\">{me['nickname']}</span> さん "
        f"<img class=\"icon\" src=\"{me['icon_path']}\" alt=\"\" width=\"24\" height=\"24\"></p>"
        "<nav><a href=\"/community\">みんなのひろば</a> | <a href=\"/mypage\">マイページ</a></nav>"
        "</header>"
    )


def render_page(title: str, me: dict, body: str) -> HTMLResponse:
    page = (
        "<!doctype html><html lang=\"ja\"><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(title)}</title></head><body>"
        f"{render_header(me)}{body}</body></html>"
    )
    return HTMLResponse(content=page)


@app.get("/ready")
def ready():
    with get_conn() as conn:
        cnt = conn.execute("SELECT count(*) AS cnt FROM lab_members").fetchone()["cnt"]
    return {"status": "ok", "service": SERVICE_ID, "variant": "vulnerable-main", "members_seeded": cnt}


@app.get("/static/icons/{icon_file}")
def static_icon(icon_file: str):
    name = icon_file.removesuffix(".svg")
    if not icon_file.endswith(".svg") or name not in ICON_SVGS:
        raise HTTPException(status_code=404, detail="icon_not_found")
    return Response(content=ICON_SVGS[name], media_type="image/svg+xml")


@app.get("/community", response_class=HTMLResponse)
def community_page(lab_session: Optional[str] = Cookie(default=None)):
    with get_conn() as conn:
        me = current_member(conn, lab_session)
        members = conn.execute(
            "SELECT member_no, nickname, icon_path FROM lab_members ORDER BY member_no"
        ).fetchall()
    # 不備2（表示の層）：ほかの会員のニックネームとアイコンも、そのまま HTML に埋め込んでいる。
    items = "".join(
        f"<li data-member-no=\"{m['member_no']}\">"
        f"<img class=\"icon\" src=\"{m['icon_path']}\" alt=\"\" width=\"24\" height=\"24\"> "
        f"<span class=\"nick\">{m['nickname']}</span></li>"
        for m in members
    )
    body = f"<h1>みんなのひろば（デモ）</h1><ul id=\"members\">{items}</ul>"
    return render_page("みんなのひろば（デモ）", me, body)


@app.get("/mypage", response_class=HTMLResponse)
def my_page(lab_session: Optional[str] = Cookie(default=None)):
    with get_conn() as conn:
        me = current_member(conn, lab_session)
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
def api_me(lab_session: Optional[str] = Cookie(default=None)):
    with get_conn() as conn:
        me = current_member(conn, lab_session)
    return me


@app.put("/api/members/{member_no}/profile")
def update_profile(
    member_no: int,
    payload: Any = Body(...),
    lab_session: Optional[str] = Cookie(default=None),
):
    # 不備1（変更の層）：
    # ログインしているかどうかしか確かめていない。要求の中の member_no が
    # ログイン中の会員本人の番号かどうかを確かめずに、指定された会員の登録情報を書き換える。
    # 値の形（長さ・使える文字・アイコンの候補）も確かめていない。
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="invalid_profile_input")
    nickname = payload.get("nickname")
    icon_path = payload.get("icon_path")
    if nickname is None and icon_path is None:
        raise HTTPException(status_code=400, detail="nothing_to_update")
    for value in (nickname, icon_path):
        if value is not None and not isinstance(value, str):
            raise HTTPException(status_code=400, detail="invalid_profile_input")
    with get_conn() as conn:
        _me = current_member(conn, lab_session)
        row = conn.execute(
            """
            UPDATE lab_members
            SET nickname = COALESCE(%s, nickname), icon_path = COALESCE(%s, icon_path)
            WHERE member_no = %s
            RETURNING member_no, nickname, icon_path
            """,
            (nickname, icon_path, member_no),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="member_not_found")
    return row


@app.get("/api/books")
def list_my_books(lab_session: Optional[str] = Cookie(default=None)):
    with get_conn() as conn:
        me = current_member(conn, lab_session)
        books = conn.execute(
            "SELECT book_id, book_title, is_private FROM lab_recipe_books WHERE owner_member_no = %s ORDER BY book_id",
            (me["member_no"],),
        ).fetchall()
    return {"books": books}


@app.get("/api/books/{book_id}")
def get_book(book_id: int, lab_session: Optional[str] = Cookie(default=None)):
    # 不備3（非公開データの層）：
    # ログインしているかどうかしか確かめていない。レシピ帳が非公開（is_private）かどうか、
    # 開こうとしている会員が持ち主かどうかを確かめずに、名前とレシピの一覧を返す。
    with get_conn() as conn:
        _me = current_member(conn, lab_session)
        book = conn.execute(
            "SELECT book_id, book_title, is_private FROM lab_recipe_books WHERE book_id = %s",
            (book_id,),
        ).fetchone()
        if not book:
            raise HTTPException(status_code=404, detail="book_not_found")
        entries = conn.execute(
            "SELECT entry_id, recipe_title FROM lab_book_entries WHERE book_id = %s ORDER BY entry_id",
            (book_id,),
        ).fetchall()
    for entry in entries:
        entry["photo_url"] = f"/api/books/{book_id}/photos/{entry['entry_id']}"
    return {"book": book, "entries": entries}


@app.get("/api/books/{book_id}/photos/{entry_id}")
def get_book_photo(book_id: int, entry_id: int, lab_session: Optional[str] = Cookie(default=None)):
    # 不備3（写真の取得）：こちらも持ち主かどうかを確かめずに写真（ダミーの画像）を返す。
    with get_conn() as conn:
        _me = current_member(conn, lab_session)
        entry = conn.execute(
            "SELECT entry_id, photo_caption FROM lab_book_entries WHERE book_id = %s AND entry_id = %s",
            (book_id, entry_id),
        ).fetchone()
    if not entry:
        raise HTTPException(status_code=404, detail="photo_not_found")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="160" role="img">'
        '<rect width="240" height="160" fill="#f3efe6"/>'
        f'<text x="12" y="84" font-size="12">{html.escape(entry["photo_caption"])}</text></svg>'
    )
    return Response(content=svg, media_type="image/svg+xml")
