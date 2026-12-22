create table delivery_drafts (
  id bigserial primary key,
  user_id bigint not null references users on delete cascade,
  channel text not null,
  external_id text not null,
  payload jsonb not null,
  state text not null check (state in ('preparing', 'ready')),
  expires_at timestamptz not null default now() + interval '15 minutes',
  unique (user_id, channel, external_id)
);
create index delivery_drafts_expiry on delivery_drafts(expires_at);
