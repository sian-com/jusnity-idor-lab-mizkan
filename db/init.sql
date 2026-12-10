-- 教材用の架空データベース初期化スクリプト（solution：最小権限・追記専用の監査ログ）
-- 実在の人物・企業・サービス・認証情報は一切含まない。

CREATE ROLE lab_app WITH
    LOGIN
    PASSWORD 'lab_app_demo_pass'
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOINHERIT
    NOREPLICATION
    NOBYPASSRLS;

REVOKE ALL ON DATABASE lab_circle FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;

GRANT CONNECT ON DATABASE lab_circle TO lab_app;
GRANT USAGE ON SCHEMA public TO lab_app;

CREATE TABLE lab_members (
    member_no INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    nickname TEXT NOT NULL,
    icon_path TEXT NOT NULL DEFAULT '/static/icons/leaf.svg',
    reward_exchange_count INTEGER NOT NULL DEFAULT 0,
    campaign_entry_count INTEGER NOT NULL DEFAULT 0
);

INSERT INTO lab_members (member_no, email, nickname, icon_path, reward_exchange_count, campaign_entry_count) VALUES
    (5001, 'haruka@example.invalid', 'はるか', '/static/icons/leaf.svg', 3, 5),
    (5002, 'minato@example.invalid', 'みなと', '/static/icons/spoon.svg', 0, 1),
    (5003, 'komugi@example.invalid', 'こむぎ', '/static/icons/pot.svg', 7, 2),
    (5004, 'aoi@example.invalid', 'あおい', '/static/icons/leaf.svg', 1, 0);

CREATE TABLE lab_sessions (
    session_sha256 TEXT PRIMARY KEY CHECK (char_length(session_sha256) = 64),
    member_no INTEGER NOT NULL REFERENCES lab_members(member_no)
);

INSERT INTO lab_sessions (session_sha256, member_no) VALUES
    (encode(sha256('lab-session-alpha'::bytea), 'hex'), 5001),
    (encode(sha256('lab-session-bravo'::bytea), 'hex'), 5002),
    (encode(sha256('lab-session-charlie'::bytea), 'hex'), 5003),
    (encode(sha256('lab-session-delta'::bytea), 'hex'), 5004);

CREATE TABLE lab_recipe_books (
    book_id INTEGER PRIMARY KEY,
    owner_member_no INTEGER NOT NULL REFERENCES lab_members(member_no),
    book_title TEXT NOT NULL,
    is_private BOOLEAN NOT NULL DEFAULT TRUE
);

INSERT INTO lab_recipe_books (book_id, owner_member_no, book_title, is_private) VALUES
    (7001, 5001, '平日の時短おかず（架空）', TRUE),
    (7002, 5001, 'みんなに見せる週末ごはん（架空）', FALSE),
    (7003, 5003, '家族の記念日メニュー（架空）', TRUE),
    (7004, 5002, 'お弁当の作り置き（架空）', TRUE);

CREATE TABLE lab_book_entries (
    entry_id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES lab_recipe_books(book_id),
    recipe_title TEXT NOT NULL,
    photo_caption TEXT NOT NULL
);

INSERT INTO lab_book_entries (entry_id, book_id, recipe_title, photo_caption) VALUES
    (8001, 7001, '鶏むね肉の照り焼き（架空）', 'PHOTO-8001 ダミーの料理写真'),
    (8002, 7001, '豆腐ときのこのスープ（架空）', 'PHOTO-8002 ダミーの料理写真'),
    (8003, 7002, '野菜たっぷりカレー（架空）', 'PHOTO-8003 ダミーの料理写真'),
    (8004, 7003, '煮込みハンバーグ（架空）', 'PHOTO-8004 ダミーの料理写真'),
    (8005, 7003, 'いちごのケーキ（架空）', 'PHOTO-8005 ダミーの料理写真'),
    (8006, 7004, 'そぼろ三色弁当（架空）', 'PHOTO-8006 ダミーの料理写真');

-- 監査ログ：固定語彙の CHECK 付き。氏名・メール・セッション値は入れない運用。
CREATE TABLE lab_audit_events (
    event_id SERIAL PRIMARY KEY,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    actor_member_no INTEGER,
    action TEXT NOT NULL CHECK (action IN (
        'community_page', 'update_profile', 'books_list', 'book_detail', 'book_photo')),
    target_ref TEXT NOT NULL CHECK (char_length(target_ref) BETWEEN 1 AND 160),
    decision TEXT NOT NULL CHECK (decision IN ('allowed', 'denied_forbidden')),
    detail TEXT NOT NULL DEFAULT '' CHECK (char_length(detail) <= 160)
);

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC;

-- 読み取りは必要な列だけ。会員情報の更新は nickname / icon_path のみ。
GRANT SELECT (member_no, email, nickname, icon_path, reward_exchange_count, campaign_entry_count) ON lab_members TO lab_app;
GRANT UPDATE (nickname, icon_path) ON lab_members TO lab_app;
GRANT SELECT (session_sha256, member_no) ON lab_sessions TO lab_app;
GRANT SELECT (book_id, owner_member_no, book_title, is_private) ON lab_recipe_books TO lab_app;
GRANT SELECT (entry_id, book_id, recipe_title, photo_caption) ON lab_book_entries TO lab_app;

-- 監査ログは追記のみ。アプリロールからの参照・改ざん・削除はできない。
GRANT INSERT (actor_member_no, action, target_ref, decision, detail) ON lab_audit_events TO lab_app;
GRANT USAGE, SELECT ON SEQUENCE lab_audit_events_event_id_seq TO lab_app;
