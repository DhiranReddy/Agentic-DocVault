alter table documents add column if not exists location text not null default '';
alter table documents add column if not exists drive_folder_id text;
create index if not exists documents_location on documents(user_id, location);
