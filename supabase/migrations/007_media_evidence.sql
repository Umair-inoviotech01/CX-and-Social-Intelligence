-- Finding review state and stored video keyframes for the evidence viewer.
-- Every table is org-scoped, RLS-enabled, and closed to browser roles.

alter table public.media_findings
  add column if not exists review_status text not null default 'pending';

alter table public.media_findings
  drop constraint if exists media_findings_review_status_check;

alter table public.media_findings
  add constraint media_findings_review_status_check
    check (review_status in ('pending', 'confirmed', 'rejected'));

create table if not exists public.media_keyframes (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  asset_id bigint not null references public.media_assets (id) on delete cascade,
  start_sec numeric not null,
  storage_path text not null,
  created_at timestamptz not null default now(),
  constraint media_keyframes_org_storage_path_unique unique (org_id, storage_path)
);

create index if not exists media_keyframes_org_id_idx on public.media_keyframes (org_id);
create index if not exists media_keyframes_asset_id_idx on public.media_keyframes (asset_id);

alter table public.media_keyframes enable row level security;

revoke all on table public.media_keyframes from anon, authenticated;

grant select, insert, update, delete on table public.media_keyframes to service_role;
grant usage, select on all sequences in schema public to service_role;
