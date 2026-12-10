-- 'link' connects a chat; 'import' opens the Drive file picker. Never interchangeable.
alter table link_tokens add column if not exists purpose text not null default 'link';
alter table link_codes add column if not exists purpose text not null default 'link';
