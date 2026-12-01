-- PostgreSQL schema for the "Check your order" privacy records (Customer Request 3, PDPA).
-- Same 8 tables as the SQLite version in privacy_db.py:
--   notices, acknowledgements, consents, challenges, access_log  (privacy records)
--   users, login_attempts, password_resets                        (optional customer accounts)
--
-- How to use (pgAdmin):
--   1. Create a database, eg. "riverside_privacy"   (right-click Databases > Create > Database)
--   2. Select that database > Tools > Query Tool
--   3. Open this file (or paste it) and press Execute (F5)
-- Or from a terminal:   psql -U postgres -d riverside_privacy -f schema_postgres.sql
--
-- There is NO customers table and NO chat messages table on purpose: chat messages are never saved.

-- Every version of the privacy notice that was shown (English + Bahasa Malaysia)
CREATE TABLE IF NOT EXISTS notices (
    id           BIGSERIAL PRIMARY KEY,
    version      TEXT        NOT NULL,
    language     TEXT        NOT NULL CHECK (language IN ('en', 'bm')),
    text         TEXT        NOT NULL,
    published_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (version, language)
);

-- "This chat session saw notice X at time Y"
-- Kept 730 days, or 1 day if the person left before giving order details
CREATE TABLE IF NOT EXISTS acknowledgements (
    id                 BIGSERIAL PRIMARY KEY,
    session_id         TEXT        NOT NULL,
    notice_id          BIGINT      NOT NULL REFERENCES notices(id),
    seen_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    gave_order_details BOOLEAN     NOT NULL DEFAULT FALSE
);

-- "This chat session agreed to the AI chat (data sent outside Malaysia) / withdrew it"
-- Kept 730 days, or 1 day if the person left before giving order details
CREATE TABLE IF NOT EXISTS consents (
    id                 BIGSERIAL PRIMARY KEY,
    session_id         TEXT        NOT NULL,
    notice_id          BIGINT      NOT NULL REFERENCES notices(id),
    purpose            TEXT        NOT NULL,              -- eg. 'ai_chat_cross_border'
    given_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    withdrawn_at       TIMESTAMPTZ,                       -- NULL = consent still active
    gave_order_details BOOLEAN     NOT NULL DEFAULT FALSE
);

-- Customer accounts (optional: guests can still check one order without an account).
-- Only a salted PBKDF2 hash of the password is stored, never the password.
-- Kept until the customer asks to delete the account; unconfirmed sign-ups are deleted after 1 day.
CREATE TABLE IF NOT EXISTS users (
    id            BIGSERIAL PRIMARY KEY,
    email         TEXT        NOT NULL UNIQUE,
    password_hash TEXT        NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    verified_at   TIMESTAMPTZ,                            -- NULL until the sign-up code is confirmed
    last_login_at TIMESTAMPTZ
);

-- Sign-in tries, stored by a hash of the e-mail (3 wrong in a row -> blocked for 2 minutes). Kept 90 days.
CREATE TABLE IF NOT EXISTS login_attempts (
    id        BIGSERIAL PRIMARY KEY,
    email_key TEXT        NOT NULL,                       -- sha256 of the e-mail, not the e-mail
    success   BOOLEAN     NOT NULL,
    at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Password reset links: only a hash of the token. Works 30 minutes, once; one request per 24 hours.
-- Kept 2 days (so the 24-hour rule can be checked).
CREATE TABLE IF NOT EXISTS password_resets (
    id         BIGSERIAL PRIMARY KEY,
    user_id    BIGINT      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT        NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    used_at    TIMESTAMPTZ
);

-- One-time codes. Only a salted hash is stored, never the code itself.
-- A code works 10 minutes; the record is deleted after 1 day.
CREATE TABLE IF NOT EXISTS challenges (
    id          BIGSERIAL PRIMARY KEY,
    session_id  TEXT        NOT NULL,
    purpose     TEXT        NOT NULL DEFAULT 'order' CHECK (purpose IN ('order', 'signup')),
    user_id     BIGINT REFERENCES users(id) ON DELETE CASCADE,  -- sign-up: NULL when the e-mail cannot be used
    order_id    TEXT,                                     -- NULL when order number + e-mail did not match
    salt        TEXT        NOT NULL,
    code_hash   TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    tries_left  INTEGER     NOT NULL CHECK (tries_left >= 0),
    verified_at TIMESTAMPTZ
);

-- Upgrade a challenges table made by the first version of this file (it had no purpose / user_id).
-- Safe to run again: IF NOT EXISTS skips columns that are already there.
ALTER TABLE challenges ADD COLUMN IF NOT EXISTS purpose TEXT NOT NULL DEFAULT 'order';
ALTER TABLE challenges ADD COLUMN IF NOT EXISTS user_id BIGINT REFERENCES users(id) ON DELETE CASCADE;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'challenges_purpose_check') THEN
        ALTER TABLE challenges ADD CONSTRAINT challenges_purpose_check CHECK (purpose IN ('order', 'signup'));
    END IF;
END $$;

-- Staff and customers share ONE log-in screen. The role decides where they go after log-in:
--   'customer' -> customer page (default; sign-up on the page always makes a customer)
--   'emp'      -> staff pages (agent work page, pending approval, dashboard). Made only by seed_demo_data.py.
ALTER TABLE users ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'customer';
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'users_role_check') THEN
        ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('customer', 'emp'));
    END IF;
END $$;

-- One row per support ticket the staff agent handled (for the Pending approval tab and the Dashboard).
-- case_id = the LangGraph thread id; the paused graph itself is saved by LangGraph's own checkpoint tables.
CREATE TABLE IF NOT EXISTS cases (
    case_id        TEXT        PRIMARY KEY,
    ticket         TEXT        NOT NULL,
    customer_email TEXT,
    order_id       TEXT,
    category       TEXT,
    urgency        TEXT,
    sentiment      TEXT,
    risk_reasons   TEXT,
    status         TEXT        NOT NULL CHECK (status IN ('running', 'pending', 'sent', 'escalated', 'failed')),
    decision       TEXT,                                   -- auto / approved / edited / rejected
    created_by     BIGINT REFERENCES users(id) ON DELETE SET NULL,   -- staff who ran the agent
    decided_by     BIGINT REFERENCES users(id) ON DELETE SET NULL,   -- staff who approved / rejected
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at   TIMESTAMPTZ                             -- NULL while running / pending
);
-- 'chat' = unimportant inquiry answered directly in the chat box (no e-mail). Added after the first version.
-- 'ack'  = acknowledgement e-mailed, case OPEN until staff send the final reply (then 'sent').
ALTER TABLE cases DROP CONSTRAINT IF EXISTS cases_status_check;
ALTER TABLE cases ADD CONSTRAINT cases_status_check
    CHECK (status IN ('running', 'pending', 'ack', 'sent', 'escalated', 'failed', 'chat'));
ALTER TABLE cases ADD COLUMN IF NOT EXISTS follow_up TEXT;      -- the final reply staff sent after an acknowledgement
-- Where the case came from: 'staff' (ticket typed on the Agent work page) or 'customer_chat' (customer page).
-- Customer chat answers are only counted: their message text is NOT kept (ticket = a placeholder).
ALTER TABLE cases ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'staff';
CREATE INDEX IF NOT EXISTS idx_cases_status    ON cases (status, created_at);
CREATE INDEX IF NOT EXISTS idx_cases_completed ON cases (completed_at);

-- Security events (code sent, wrong code, verified, locked...). Never an e-mail, name or code.
-- Kept 90 days.
CREATE TABLE IF NOT EXISTS access_log (
    id         BIGSERIAL PRIMARY KEY,
    session_id TEXT        NOT NULL,
    event      TEXT        NOT NULL,
    detail     TEXT,
    at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Indexes for the lookups the app does (by session) and for the daily clean-up (by time)
CREATE INDEX IF NOT EXISTS idx_ack_session        ON acknowledgements (session_id);
CREATE INDEX IF NOT EXISTS idx_consents_session   ON consents (session_id);
CREATE INDEX IF NOT EXISTS idx_challenges_session ON challenges (session_id);
CREATE INDEX IF NOT EXISTS idx_challenges_created ON challenges (created_at);
CREATE INDEX IF NOT EXISTS idx_access_log_at      ON access_log (at);
CREATE INDEX IF NOT EXISTS idx_login_email_at     ON login_attempts (email_key, at);
CREATE INDEX IF NOT EXISTS idx_resets_user        ON password_resets (user_id, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_resets_token ON password_resets (token_hash);

-- Retention clean-up (PDPA Retention principle). Same rules as purge_expired() in privacy_db.py.
-- Run it daily, eg. with pgAgent / cron:   SELECT purge_expired();
CREATE OR REPLACE FUNCTION purge_expired() RETURNS void LANGUAGE sql AS $$
    DELETE FROM challenges       WHERE created_at < now() - INTERVAL '1 day';
    DELETE FROM access_log       WHERE at         < now() - INTERVAL '90 days';
    DELETE FROM login_attempts   WHERE at         < now() - INTERVAL '90 days';
    DELETE FROM password_resets  WHERE created_at < now() - INTERVAL '2 days';
    DELETE FROM users            WHERE verified_at IS NULL AND created_at < now() - INTERVAL '1 day'
                                   AND id NOT IN (SELECT user_id FROM password_resets);
    DELETE FROM acknowledgements WHERE NOT gave_order_details AND seen_at  < now() - INTERVAL '1 day';
    DELETE FROM acknowledgements WHERE seen_at  < now() - INTERVAL '730 days';
    DELETE FROM consents         WHERE NOT gave_order_details AND given_at < now() - INTERVAL '1 day';
    DELETE FROM consents         WHERE given_at < now() - INTERVAL '730 days';
$$;

-- The notice texts are inserted by the app (privacy_db.init_db) so the text always matches the code.
