create table pending_filings (
  id bigserial primary key,
  user_id bigint not null references users on delete cascade,
  channel text not null,
  external_id text not null,
  message jsonb not null,
  state text not null check (state in ('preparing', 'ready')),
  expires_at timestamptz not null default now() + interval '15 minutes',
  unique(user_id, channel, external_id)
);
create index pending_filings_expiry on pending_filings(expires_at);
