alter table processed_updates add column if not exists seen_at timestamptz not null default now();
