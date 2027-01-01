-- Media assets and analysis findings. Files live in a private Storage bucket.
-- Every table is org-scoped, RLS-enabled, and closed to browser roles.

create table public.media_assets (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  mention_id bigint references public.mentions (id) on delete set null,
  type text not null,
  storage_path text not null,
  status text not null default 'queued',
  error text,
  content_type text,
  byte_size integer,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint media_assets_type_check
    check (type in ('image', 'video', 'audio')),
  constraint media_assets_status_check
    check (status in ('queued', 'processing', 'ready', 'failed')),
  constraint media_assets_org_storage_path_unique unique (org_id, storage_path)
);

create table public.media_findings (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  asset_id bigint not null references public.media_assets (id) on delete cascade,
  kind text not null,
  text text,
  confidence numeric,
  box jsonb,
  start_sec numeric,
  end_sec numeric,
  provider text,
  created_at timestamptz not null default now(),
  constraint media_findings_kind_check
    check (kind in ('ocr', 'logo', 'object', 'transcript'))
);

create index media_assets_org_id_idx on public.media_assets (org_id);
create index media_assets_mention_id_idx on public.media_assets (mention_id);
create index media_findings_org_id_idx on public.media_findings (org_id);
create index media_findings_asset_id_idx on public.media_findings (asset_id);

alter table public.media_assets enable row level security;
alter table public.media_findings enable row level security;

revoke all on table public.media_assets from anon, authenticated;
revoke all on table public.media_findings from anon, authenticated;

grant select, insert, update, delete on table public.media_assets to service_role;
grant select, insert, update, delete on table public.media_findings to service_role;
grant usage, select on all sequences in schema public to service_role;

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'media-assets',
  'media-assets',
  false,
  52428800,
  array[
    'image/jpeg',
    'image/png',
    'image/webp',
    'image/gif',
    'video/mp4',
    'video/webm',
    'video/quicktime',
    'audio/mpeg',
    'audio/wav',
    'audio/mp4',
    'audio/ogg',
    'audio/webm'
  ]
)
on conflict (id) do update
set
  public = false,
  file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;
