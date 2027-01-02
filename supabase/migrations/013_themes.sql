-- Org-scoped discovered themes and mention assignments.
-- Browser roles cannot read these tables. The backend uses the service role
-- and always filters by org_id.

create table if not exists public.themes (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  name text not null,
  canonical_key text not null,
  status text not null default 'pending',
  provider text not null,
  renamed boolean not null default false,
  merged_into_id bigint references public.themes (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint themes_status_check
    check (status in ('pending', 'approved')),
  constraint themes_provider_check
    check (provider in ('mock', 'gemini', 'manual'))
);

create unique index if not exists themes_org_canonical_active_unique
  on public.themes (org_id, canonical_key)
  where merged_into_id is null;

create unique index if not exists themes_org_name_active_unique
  on public.themes (org_id, name)
  where merged_into_id is null;

create table if not exists public.mention_themes (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  mention_id bigint not null references public.mentions (id) on delete cascade,
  theme_id bigint not null references public.themes (id) on delete cascade,
  created_at timestamptz not null default now(),
  constraint mention_themes_org_mention_theme_unique unique (org_id, mention_id, theme_id)
);

create index if not exists themes_org_id_idx on public.themes (org_id);
create index if not exists themes_merged_into_id_idx on public.themes (merged_into_id);
create index if not exists mention_themes_org_id_idx on public.mention_themes (org_id);
create index if not exists mention_themes_mention_id_idx on public.mention_themes (mention_id);
create index if not exists mention_themes_theme_id_idx on public.mention_themes (theme_id);

alter table public.themes enable row level security;
alter table public.mention_themes enable row level security;

revoke all on table public.themes from anon, authenticated;
revoke all on table public.mention_themes from anon, authenticated;

grant select, insert, update, delete on table public.themes to service_role;
grant select, insert, update, delete on table public.mention_themes to service_role;
grant usage, select on all sequences in schema public to service_role;
