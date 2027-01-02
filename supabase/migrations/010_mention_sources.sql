-- Extra mention fields for multi-source listening. Existing YouTube rows stay valid.

alter table public.mentions
  add column if not exists item_type text not null default 'comment',
  add column if not exists media_links jsonb not null default '[]'::jsonb;

alter table public.mentions
  drop constraint if exists mentions_item_type_check;

alter table public.mentions
  add constraint mentions_item_type_check
  check (item_type in ('post', 'comment', 'feedback', 'blog'));

alter table public.media_assets
  add column if not exists source_url text;

create unique index if not exists media_assets_org_mention_source_url_uidx
  on public.media_assets (org_id, mention_id, source_url)
  where source_url is not null and mention_id is not null;
