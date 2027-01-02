-- Org-scoped tags, keyword rules, and mention assignments.
-- Browser roles cannot read these tables. The backend uses the service role
-- and always filters by org_id.

create table if not exists public.tags (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  name text not null,
  type text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint tags_type_check
    check (type in ('brand', 'competitor', 'product', 'location', 'theme', 'cohort')),
  constraint tags_org_name_unique unique (org_id, name)
);

create table if not exists public.tag_rules (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  tag_id bigint not null references public.tags (id) on delete cascade,
  keywords text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint tag_rules_org_tag_keywords_unique unique (org_id, tag_id, keywords)
);

create table if not exists public.mention_tags (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  mention_id bigint not null references public.mentions (id) on delete cascade,
  tag_id bigint not null references public.tags (id) on delete cascade,
  source text not null,
  removed boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint mention_tags_source_check
    check (source in ('rule', 'ai', 'manual')),
  constraint mention_tags_org_mention_tag_unique unique (org_id, mention_id, tag_id)
);

create index if not exists tags_org_id_idx on public.tags (org_id);
create index if not exists tag_rules_org_id_idx on public.tag_rules (org_id);
create index if not exists tag_rules_tag_id_idx on public.tag_rules (tag_id);
create index if not exists mention_tags_org_id_idx on public.mention_tags (org_id);
create index if not exists mention_tags_mention_id_idx on public.mention_tags (mention_id);
create index if not exists mention_tags_tag_id_idx on public.mention_tags (tag_id);

alter table public.tags enable row level security;
alter table public.tag_rules enable row level security;
alter table public.mention_tags enable row level security;

revoke all on table public.tags from anon, authenticated;
revoke all on table public.tag_rules from anon, authenticated;
revoke all on table public.mention_tags from anon, authenticated;

grant select, insert, update, delete on table public.tags to service_role;
grant select, insert, update, delete on table public.tag_rules to service_role;
grant select, insert, update, delete on table public.mention_tags to service_role;
grant usage, select on all sequences in schema public to service_role;
