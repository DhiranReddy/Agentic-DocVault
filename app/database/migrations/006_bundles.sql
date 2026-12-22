create table if not exists bundles(
  id bigserial primary key,
  user_id bigint not null references users on delete cascade,
  name text not null);
create unique index if not exists bundles_user_name on bundles(user_id, lower(name));
create table if not exists bundle_docs(
  bundle_id bigint not null references bundles on delete cascade,
  doc_id bigint not null references documents on delete cascade,
  position int not null,
  primary key(bundle_id, doc_id));
