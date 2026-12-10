"""reproduce.sh から呼ばれる判定本体（main 構成が脆弱であることの観測）。

やっていること（どれもローカルの架空データに対する確認。攻撃の実演ではない）:
  不備1（変更の層）  : 会員Bのセッションで、別の会員Aの member_no を指定した登録情報の更新が通ってしまう。
  不備2（表示の層）  : 会員が登録したニックネームの値が、HTML に文字実体化されず素のまま埋め込まれて返る。
  不備3（非公開の層）: 持ち主でない会員のセッションで、非公開のレシピ帳の中身と写真が取得できてしまう。
  不備4（記録の層）  : 上記の操作のあとも監査表 lab_audit_events に行が増えない。

判定は「期待する HTTP ステータス・JSON 構造・本文の有無」を1件ずつ確かめ、
1件でも想定外なら sys.exit(1)。最後に書き換えた値は元へ戻す（再実行できるように）。

ホスト側の python3 は 3.9 以降で動く（標準ライブラリのみ。型注釈の `X | None` は 3.10 以降の
書き方なので使わない）。
"""
import json
import secrets
import subprocess
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1]
NONCE = "lab" + secrets.token_hex(3)  # 毎回変わる目印（短い形にして、値の長さを制限した構成に当てても同じ所で判定できるようにする）
ALPHA = "lab-session-alpha"          # 会員5001（見る側・書き換えられる側）
BRAVO = "lab-session-bravo"          # 会員5002（別人の情報を触る側）
TARGET_NO = 5001


def fail(msg):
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
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def audit_count():
    p = subprocess.run(
        ["docker", "compose", "exec", "-T", "db", "psql", "-U", "postgres", "-d", "lab_circle",
         "-t", "-A", "-c", "SELECT count(*) FROM lab_audit_events;"],
        capture_output=True, text=True,
    )
    out = p.stdout.strip()
    return int(out) if out.isdigit() else -1


# 元の値を控える（最後に戻す）
st, body = http("GET", "/api/me", ALPHA)
if st != 200:
    fail(f"会員5001 の /api/me が 200 で返りません (status={st})")
original_nick = json.loads(body)["nickname"]

pre_audit = audit_count()
if pre_audit < 0:
    fail("監査表 lab_audit_events の件数を取得できません")

# --- 不備1（変更の層）＋不備2（表示の層） ---
# 会員B（5002）のセッションで、別人の会員5001 のニックネームを、目印入りの値に更新してみる。
marker = f'<b x="{NONCE}">'
st, body = http("PUT", f"/api/members/{TARGET_NO}/profile", BRAVO, {"nickname": marker})
if st != 200:
    fail(f"不備1: 別会員の登録情報の更新が拒否されず 200 になる想定ですが status={st} でした")
row = json.loads(body)
if row.get("member_no") != TARGET_NO or row.get("nickname") != marker:
    fail(f"不備1: 別会員の値が書き換わる想定ですが応答が {row} でした")
print("観測 不備1: 会員5002 のセッションで会員5001 のニックネームを書き換えられた（本人確認なし）")

# 書き換えた値を、会員A（持ち主）が「みんなのひろば」を開いたときの HTML で確認する。
st, html_body = http("GET", "/community", ALPHA)
if st != 200:
    fail(f"/community が 200 で返りません (status={st})")
if marker not in html_body:
    fail("不備2: 登録値が素のまま埋め込まれる想定ですが、目印がそのままの形で見つかりません")
if f"&lt;b x=&quot;{NONCE}&quot;&gt;" in html_body:
    fail("不備2: 値が文字実体化されています（main では未エスケープが想定）")
print("観測 不備2: 書き換えた値が文字実体化されず、素の HTML として会員5001 の画面に出力される")

# --- 不備3（非公開データの層） ---
# 会員B（5002）のセッションで、会員A（5001）の非公開レシピ帳 7001 を開いてみる。
st, body = http("GET", "/api/books/7001", BRAVO)
if st != 200:
    fail(f"不備3: 非当事者による非公開レシピ帳の取得が拒否されず 200 になる想定ですが status={st}")
obj = json.loads(body)
if obj.get("book", {}).get("is_private") is not True:
    fail("不備3: 対象レシピ帳 7001 は非公開（is_private=true）の想定です")
if not obj.get("entries"):
    fail("不備3: 非公開レシピ帳の中身（レシピ一覧）が返る想定です")
st, photo = http("GET", "/api/books/7001/photos/8001", BRAVO)
if st != 200 or "<svg" not in photo:
    fail(f"不備3: 非当事者による写真取得が通る想定ですが status={st}")
print("観測 不備3: 会員5002 のセッションで会員5001 の非公開レシピ帳 7001 と写真を取得できた")

# --- 不備4（記録の層） ---
post_audit = audit_count()
if post_audit != pre_audit:
    fail(f"不備4: 上記操作で監査行が増えない想定ですが pre={pre_audit} post={post_audit}")
print(f"観測 不備4: 一連の操作のあとも監査行は増えていない（pre={pre_audit} post={post_audit}）")

# 後始末：書き換えたニックネームを元へ戻す（KEEP 指定時は残す）
if "--keep" not in sys.argv:
    st, _ = http("PUT", f"/api/members/{TARGET_NO}/profile", ALPHA, {"nickname": original_nick})
    if st != 200:
        fail(f"後始末: ニックネームを元へ戻せませんでした (status={st})")
    print(f"後始末: 会員5001 のニックネームを元の値へ戻した")
