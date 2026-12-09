create extension if not exists pg_trgm;

create table if not exists users(
  id bigserial primary key,
  google_sub text unique not null,
  email text,
  drive_refresh_token_enc text,
  drive_folder_id text,
  created_at timestamptz default now());

create table if not exists chat_identities(
  channel text not null,
  external_id text not null,
  user_id bigint not null references users on delete cascade,
  created_at timestamptz default now(),
  primary key(channel, external_id));

create table if not exists link_tokens(
  token text primary key,
  channel text not null,
  external_id text not null,
  expires_at timestamptz not null,
  used_at timestamptz);

-- issued after Google sign-in; whichever chat sends it gets linked (binds sign-in to the user's own chat)
create table if not exists link_codes(
  code text primary key,
  user_id bigint not null references users on delete cascade,
  expires_at timestamptz not null,
  used_at timestamptz);

create table if not exists documents(
  id bigserial primary key,
  user_id bigint not null references users on delete cascade,
  drive_file_id text not null,
  title text not null,
  mime text,
  size bigint,
  sha256 text not null,
  doc_type text not null default 'other',
  doc_date date,
  issuer text default '',
  summary text default '',
  keywords text default '',
  content_text text default '',
  source_channel text not null,
  created_at timestamptz default now(),
  search_tsv tsvector generated always as (
    setweight(to_tsvector('english', coalesce(title,'')), 'A') ||
    setweight(to_tsvector('english', coalesce(issuer,'') || ' ' || coalesce(keywords,'')), 'B') ||
    setweight(to_tsvector('english', coalesce(summary,'')), 'C') ||
    setweight(to_tsvector('english', coalesce(content_text,'')), 'D')) stored,
  unique(user_id, sha256));

create index if not exists documents_tsv on documents using gin(search_tsv);
create index if not exists documents_title_trgm on documents using gin(title gin_trgm_ops);

-- only user text and final assistant replies, never tool calls
create table if not exists chat_messages(
  id bigserial primary key,
  user_id bigint not null references users on delete cascade,
  role text not null,
  content text not null,
  created_at timestamptz default now());
create index if not exists chat_messages_user on chat_messages(user_id, id);

create table if not exists processed_updates(
  channel text not null,
  update_id text not null,
  primary key(channel, update_id));
