"""verify_fixed.sh から呼ばれる判定本体（solution の4層を独立に検証）。

各層は「正常系が通ること」と「不備が塞がれていること」の両方を確かめる。
1項目でも期待と異なれば FAIL を出して sys.exit(1)。Python の assert は使わない（明示分岐）。
DB を書き換える検査は、目印を毎回変え、最後に元の値へ戻す（再実行できるように）。
ホスト側の python3 は 3.9 以降で動く（標準ライブラリのみ）。
"""
import html.parser
import json
import secrets
import subprocess
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1]
NONCE = "lab" + secrets.token_hex(3)
ALPHA = "lab-session-alpha"     # 会員5001
BRAVO = "lab-session-bravo"     # 会員5002
CHARLIE = "lab-session-charlie"  # 会員5003
DELTA = "lab-session-delta"     # 会員5004
ICON_DEFAULTS = {"/static/icons/leaf.svg", "/static/icons/spoon.svg", "/static/icons/pot.svg"}


def fail(msg: str):
    print(f"FAIL: {msg}", file=sys.stderr)
    sys.exit(1)


def http(method, path, session=None, body=None):
    req = urllib.request.Request(BASE + path, method=method)
    if session:
        req.add_header("Cookie", f"lab_session={session}")
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, data=data, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace"), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), {k.lower(): v for k, v in e.headers.items()}


def psql(sql: str) -> str:
    p = subprocess.run(
        ["docker", "compose", "exec", "-T", "db", "psql", "-U", "postgres", "-d", "lab_circle",
         "-t", "-A", "-c", sql],
        capture_output=True, text=True,
    )
    if p.returncode != 0:
        fail(f"psql 失敗: {p.stderr.strip()}")
    return p.stdout.strip()


class TagCollector(html.parser.HTMLParser):
    """HTML を実際に解析して、出てきた属性名と <img> の src を集める（文字列の一致だけに頼らない）。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.attr_names = set()
        self.img_srcs = []

    def handle_starttag(self, tag, attrs):
        for name, _value in attrs:
            self.attr_names.add(name)
        if tag == "img":
            self.img_srcs.append(dict(attrs).get("src"))

    handle_startendtag = handle_starttag


def parse_tags(text):
    collector = TagCollector()
    collector.feed(text)
    collector.close()
    return collector


def body_is(text, expected_detail):
    try:
        return json.loads(text) == {"detail": expected_detail}
    except Exception:
        return False


start_events = int(psql("SELECT count(*) FROM lab_audit_events;") or "-1")
if start_events < 0:
    fail("監査表の件数を取得できません")

# 元のニックネームを控える
st, body, _ = http("GET", "/api/me", ALPHA)
if st != 200:
    fail(f"/api/me(会員5001) が 200 で返りません status={st}")
orig_nick = json.loads(body)["nickname"]

# ========== 層1：変更の層 ==========
# 正常系：本人が自分の nickname を更新できる
st, body, _ = http("PUT", "/api/members/5001/profile", ALPHA, {"nickname": orig_nick})
if st != 200 or json.loads(body).get("member_no") != 5001:
    fail(f"層1 正常系: 本人の更新が 200 になりません status={st} body={body[:120]}")
# 不備1 封鎖：会員5002 が会員5001 を更新しようとすると 403（同一本文）
st, body, _ = http("PUT", "/api/members/5001/profile", BRAVO, {"nickname": "x"})
if st != 403 or not body_is(body, "forbidden_not_self"):
    fail(f"層1: 他会員への更新が 403(forbidden_not_self) になりません status={st} body={body[:120]}")
# 存在しない番号でも同一の 403（番号の存在を見分けさせない）
st, body, _ = http("PUT", "/api/members/9999/profile", BRAVO, {"nickname": "x"})
if st != 403 or not body_is(body, "forbidden_not_self"):
    fail(f"層1: 非存在番号への更新が同一 403 になりません status={st} body={body[:120]}")
# 値の形：長すぎる nickname、未知の icon_key、余分なキーは 4xx で拒否
st, _, _ = http("PUT", "/api/members/5001/profile", ALPHA, {"nickname": "あ" * 25})
if st not in (400, 422):
    fail(f"層1: 長すぎる nickname が拒否されません status={st}")
st, _, _ = http("PUT", "/api/members/5001/profile", ALPHA, {"icon_key": "danger"})
if st not in (400, 422):
    fail(f"層1: 未知の icon_key が拒否されません status={st}")
st, _, _ = http("PUT", "/api/members/5001/profile", ALPHA, {"icon_path": "/x"})
if st not in (400, 422):
    fail(f"層1: 想定外のキー(icon_path)が拒否されません status={st}")
print("PASS 層1(変更): 本人のみ更新可・他会員/非存在は同一403・値の形も検証")

# ========== 層2：表示の層 ==========
# 本人が目印入りの値を自分の nickname に登録し、/community の HTML で文字実体化されて出ることを確認
marker_raw = f'<b x="{NONCE}">'
marker_escaped = f'&lt;b x=&quot;{NONCE}&quot;&gt;'
st, _, _ = http("PUT", "/api/members/5001/profile", ALPHA, {"nickname": marker_raw})
if st != 200:
    fail(f"層2: 目印の登録(本人)が 200 になりません status={st}")
st, html_body, _ = http("GET", "/community", ALPHA)
if st != 200:
    fail(f"層2: /community が 200 になりません status={st}")
if marker_raw in html_body:
    fail("層2: 登録値が素の HTML のまま出力されています（未エスケープ）")
if marker_escaped not in html_body:
    fail("層2: 登録値が文字実体化されて出力されていません")
# アイコンは既定候補のみ（任意パスは保存されない）
st, body, _ = http("PUT", "/api/members/5001/profile", ALPHA, {"icon_key": "pot"})
if st != 200 or json.loads(body).get("icon_path") != "/static/icons/pot.svg":
    fail(f"層2: icon_key が既定候補へ正規化されません body={body[:120]}")
# 出力側のアイコン：入力の検証を通らない経路（DB への直接の書き込み）で、属性を閉じる形の値が
# icon_path に入っていても、src 属性から抜けた形で出力されないこと（出力時の正規化を外すと落ちる）。
# 会員5004 の icon_path に目印を入れ、会員5004 の画面（ヘッダーと一覧の両方に出る）で確かめる。
orig_icon4 = psql("SELECT icon_path FROM lab_members WHERE member_no = 5004;")
if orig_icon4 not in ICON_DEFAULTS:
    fail(f"層2: 会員5004 の icon_path が初期値ではありません ({orig_icon4!r})。docker compose down -v からやり直してください")
icon_seed = f'x" data-m="{NONCE}'
psql(f"UPDATE lab_members SET icon_path = '{icon_seed}' WHERE member_no = 5004;")
seeded = psql("SELECT icon_path FROM lab_members WHERE member_no = 5004;")
pages = [(path, http("GET", path, DELTA)) for path in ("/community", "/mypage")]
# 判定の前に必ず元へ戻す（途中で落ちても目印を残さない）
psql(f"UPDATE lab_members SET icon_path = '{orig_icon4}' WHERE member_no = 5004;")
if seeded != icon_seed:
    fail("層2: 検査用の icon_path を DB に入れられませんでした")
for path, (st, page, _) in pages:
    if st != 200:
        fail(f"層2: {path}(会員5004) が 200 になりません status={st}")
    tags = parse_tags(page)
    if "data-m" in tags.attr_names or f'data-m="{NONCE}"' in page:
        fail(f"層2: {path} で icon_path の値が src 属性を抜けて出力されています（未エスケープ）")
    expected_imgs = 5 if path == "/community" else 1
    if len(tags.img_srcs) < expected_imgs:
        fail(f"層2: {path} のアイコン画像が {expected_imgs} 個以上出ていません (count={len(tags.img_srcs)})")
    bad = [src for src in tags.img_srcs if src not in ICON_DEFAULTS]
    if bad:
        fail(f"層2: {path} のアイコンが既定候補のパスへ正規化されていません src={bad[:2]}")
print("PASS 層2(表示): 登録値は文字実体化され、アイコンは既定候補のみ（DB に直接入った値も出力時に正規化）")

# ========== 層3：非公開データの層 ==========
# 正常系：持ち主(5001)は非公開レシピ帳 7001 を取得できる
st, body, hdr = http("GET", "/api/books/7001", ALPHA)
if st != 200 or not json.loads(body).get("entries"):
    fail(f"層3 正常系: 持ち主の非公開レシピ帳取得が 200 になりません status={st}")
if hdr.get("cache-control") != "no-store":
    fail("層3: レシピ帳応答に Cache-Control: no-store がありません")
# 正常系：公開レシピ帳 7002 は会員5002 も取得できる（全部拒否にしていない）
st, _, _ = http("GET", "/api/books/7002", BRAVO)
if st != 200:
    fail(f"層3 正常系: 公開レシピ帳が他会員に 200 で返りません status={st}")
# 不備3 封鎖：非当事者(5002)は非公開 7001 を取得できない（同一 403）
st, body, _ = http("GET", "/api/books/7001", BRAVO)
if st != 403 or not body_is(body, "forbidden_or_not_owner"):
    fail(f"層3: 非当事者の非公開取得が 403 になりません status={st} body={body[:120]}")
# 非存在も同一 403
st, body, _ = http("GET", "/api/books/9999", ALPHA)
if st != 403 or not body_is(body, "forbidden_or_not_owner"):
    fail(f"層3: 非存在レシピ帳が同一 403 になりません status={st}")
# 写真：持ち主は自分の非公開写真を取得できる
st, photo, _ = http("GET", "/api/books/7001/photos/8001", ALPHA)
if st != 200 or "<svg" not in photo:
    fail(f"層3: 持ち主の写真取得が 200 になりません status={st}")
# 写真：非当事者は非公開写真を取得できない
st, body, _ = http("GET", "/api/books/7001/photos/8001", BRAVO)
if st != 403 or not body_is(body, "forbidden_or_not_owner"):
    fail(f"層3: 非当事者の写真取得が 403 になりません status={st}")
# 写真の横断指定：公開帳7002(5001所有)のURLに、非公開帳7003(5003所有)の entry 8004 を当てても取れない
st, body, _ = http("GET", "/api/books/7002/photos/8004", ALPHA)
if st != 403 or not body_is(body, "forbidden_or_not_owner"):
    fail(f"層3: レシピ帳をまたぐ写真指定が 403 になりません status={st} body={body[:120]}")
print("PASS 層3(非公開): 持ち主のみ・公開は誰でも・非当事者/非存在/横断指定は同一403")

# ========== 層4：記録の層 ==========
new_json = psql(
    "SELECT coalesce(json_agg(t)::text,'[]') FROM "
    f"(SELECT actor_member_no, action, target_ref, decision, detail FROM lab_audit_events "
    f"WHERE event_id > {start_events} ORDER BY event_id) t;"
)
try:
    rows = json.loads(new_json)
except Exception:
    fail("層4: 監査行を JSON として読めません")
if len(rows) < 6:
    fail(f"層4: この検査で監査行が十分に増えていません added={len(rows)}")
decisions = {r.get("decision") for r in rows}
if "allowed" not in decisions or "denied_forbidden" not in decisions:
    fail(f"層4: 許可と拒否の両方が記録されていません decisions={decisions}")
# 個人情報・セッション値が監査に混ざっていない
for leak in ("haruka@example.invalid", "minato@example.invalid", "lab-session", NONCE, "はるか"):
    if leak in new_json:
        fail(f"層4: 監査ログに含めてはいけない値 '{leak}' が混入しています")
# DB 権限：アプリロール lab_app は監査行を UPDATE / DELETE / SELECT できない（42501）
for label, sql in (
    ("update", "UPDATE lab_audit_events SET decision = 'allowed'"),
    ("delete", "DELETE FROM lab_audit_events"),
    ("select", "SELECT * FROM lab_audit_events LIMIT 1"),
):
    probe = (
        "import os,psycopg,sys\n"
        "try:\n"
        "    c=psycopg.connect(os.environ['DATABASE_URL'],autocommit=True)\n"
        "    cur=c.cursor(); cur.execute('BEGIN'); "
        f"cur.execute({sql!r}); cur.execute('ROLLBACK')\n"
        "    print('OPEN')\n"
        "except psycopg.Error as e:\n"
        "    print(e.sqlstate)\n"
    )
    p = subprocess.run(
        ["docker", "compose", "exec", "-T", "api", "python3", "-c", probe],
        capture_output=True, text=True,
    )
    out = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
    if out != "42501":
        fail(f"層4: lab_app の監査ログ {label} が 42501 で拒否されません (結果={out!r} err={p.stderr.strip()[:120]})")
print(f"PASS 層4(記録): 許可/拒否を個人情報なしで記録・lab_app から改ざん/削除/参照は 42501 拒否 (added={len(rows)})")

# 後始末：ニックネームとアイコンを元へ戻す
http("PUT", "/api/members/5001/profile", ALPHA, {"nickname": orig_nick, "icon_key": "leaf"})
print("後始末: 会員5001 のニックネーム・アイコンを元へ戻した")
