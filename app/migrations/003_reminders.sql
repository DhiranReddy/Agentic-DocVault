alter table documents add column if not exists expires_on date;
alter table users add column if not exists reminders_enabled boolean not null default true;
alter table chat_identities add column if not exists last_seen_at timestamptz not null default now();
create table if not exists reminders_sent(
  doc_id bigint not null references documents on delete cascade,
  days_before int not null,
  sent_at timestamptz default now(),
  primary key(doc_id, days_before));
create index if not exists documents_expires on documents(expires_on) where expires_on is not null;
