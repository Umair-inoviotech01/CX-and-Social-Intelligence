-- Alert rules, fired alerts, and org-scoped reputation inputs.
-- Every table is org-scoped, RLS-enabled, and closed to browser roles.

create table if not exists public.alert_rules (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  name text not null,
  kind text not null,
  query_id bigint references public.listening_queries (id) on delete cascade,
  threshold numeric,
  min_count integer not null default 1,
  enabled boolean not null default true,
  state jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint alert_rules_kind_check
    check (kind in ('new_matches', 'volume_spike', 'negative_share')),
  constraint alert_rules_min_count_check
    check (min_count >= 1),
  constraint alert_rules_org_name_unique unique (org_id, name)
);

create table if not exists public.alerts (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  rule_id bigint not null references public.alert_rules (id) on delete cascade,
  kind text not null,
  title text not null,
  body text not null,
  payload jsonb not null default '{}'::jsonb,
  fingerprint text not null,
  created_at timestamptz not null default now(),
  read_at timestamptz,
  constraint alerts_kind_check
    check (kind in ('new_matches', 'volume_spike', 'negative_share')),
  constraint alerts_org_rule_fingerprint_unique unique (org_id, rule_id, fingerprint)
);

create index if not exists alert_rules_org_id_idx on public.alert_rules (org_id);
create index if not exists alerts_org_id_idx on public.alerts (org_id);
create index if not exists alerts_rule_id_idx on public.alerts (rule_id);
create index if not exists alerts_org_created_idx on public.alerts (org_id, created_at desc);

alter table public.alert_rules enable row level security;
alter table public.alerts enable row level security;

revoke all on table public.alert_rules from anon, authenticated;
revoke all on table public.alerts from anon, authenticated;

grant select, insert, update, delete on table public.alert_rules to service_role;
grant select, insert, update, delete on table public.alerts to service_role;
grant usage, select on all sequences in schema public to service_role;
