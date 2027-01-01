-- Org-scoped reference logos for OpenCV matching. Closed to browser roles.

create table public.media_logos (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  name text not null,
  storage_path text not null,
  content_type text,
  created_at timestamptz not null default now(),
  constraint media_logos_org_storage_path_unique unique (org_id, storage_path)
);

create index media_logos_org_id_idx on public.media_logos (org_id);

alter table public.media_logos enable row level security;

revoke all on table public.media_logos from anon, authenticated;

grant select, insert, update, delete on table public.media_logos to service_role;
grant usage, select on all sequences in schema public to service_role;
