-- background work that must survive a restart; a row is deleted once its work finishes
create table jobs (
  id bigserial primary key,
  kind text not null check (kind in ('chat', 'email', 'import')),
  user_id bigint references users on delete cascade,
  payload jsonb not null,
  attempts int not null default 1,
  locked_until timestamptz not null,
  created_at timestamptz not null default now()
);
create index jobs_locked_until on jobs(locked_until);

-- fixed one-minute windows, shared by every app instance
create table rate_limits (
  key text primary key,
  window_start timestamptz not null,
  hits int not null
);
