-- ข้อความรอส่ง: แจ้งลูกค้าโดยแนบไปกับ reply ครั้งถัดไป (ฟรี ไม่ใช้โควต้า) — ดู api/_lib/notices.py
create table if not exists pending_notices (
  id           bigserial primary key,
  line_user_id text not null,
  dedupe_key   text not null,                       -- เช่น slip:123 เรื่องเดียวกันมีรายการรอส่งได้รายการเดียว
  kind         text not null,
  message      jsonb not null,
  status       text not null default 'pending' check (status in ('pending','sending','sent','cancelled')),
  created_by   text,
  created_at   timestamptz not null default now(),
  claimed_at   timestamptz,
  sent_at      timestamptz
);
create index if not exists pending_notices_open_idx on pending_notices (line_user_id, created_at)
  where status in ('pending','sending');
create index if not exists pending_notices_key_idx on pending_notices (dedupe_key, id desc);
alter table pending_notices enable row level security;   -- ไม่มี policy: เข้าได้เฉพาะ service_role
