-- a delete waiting for the user's "yes"; in the database so any app instance can confirm it
create table pending_deletes (
  user_id bigint primary key references users on delete cascade,
  doc_id bigint not null,
  expires_at timestamptz not null default now() + interval '5 minutes'
);
