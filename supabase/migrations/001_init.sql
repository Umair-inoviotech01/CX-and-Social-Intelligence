-- Initial schema: queues, org-scoped tables, and RLS with no browser policies.

create extension if not exists pgmq;

do $$
begin
  if not exists (
    select 1
    from pgmq.list_queues() as queues
    where queues.queue_name = 'jobs'
  ) then
    perform pgmq.create('jobs');
  end if;
end $$;

create table public.organizations (
  id bigint generated always as identity primary key,
  name text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.memberships (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  org_id bigint not null references public.organizations (id) on delete cascade,
  role text not null,
  created_at timestamptz not null default now(),
  constraint memberships_role_check
    check (role in ('admin', 'manager', 'agent', 'viewer')),
  constraint memberships_user_org_unique unique (user_id, org_id)
);

create table public.audit_logs (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  actor_user_id uuid references auth.users (id) on delete set null,
  action text not null,
  resource_type text,
  resource_id text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create table public.oauth_connections (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  provider text not null,
  encrypted_token text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint oauth_connections_org_provider_unique unique (org_id, provider)
);

create table public.webhook_events (
  id bigint generated always as identity primary key,
  org_id bigint references public.organizations (id) on delete set null,
  provider text not null,
  event_id text not null,
  payload jsonb not null default '{}'::jsonb,
  received_at timestamptz not null default now(),
  constraint webhook_events_provider_event_id_unique unique (provider, event_id)
);

create table public.sources (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  type text not null,
  query text not null,
  cursor text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.mentions (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  source_id bigint not null references public.sources (id) on delete cascade,
  external_id text not null,
  author text,
  body text,
  published_at timestamptz,
  url text,
  search_vector tsvector generated always as (
    to_tsvector(
      'english',
      coalesce(author, '') || ' ' || coalesce(body, '')
    )
  ) stored,
  created_at timestamptz not null default now(),
  constraint mentions_org_source_external_unique unique (org_id, source_id, external_id)
);

create table public.sync_runs (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  source_id bigint not null references public.sources (id) on delete cascade,
  status text not null,
  fetched integer not null default 0,
  inserted integer not null default 0,
  error text,
  started_at timestamptz not null default now(),
  finished_at timestamptz
);

create index memberships_user_id_idx on public.memberships (user_id);
create index memberships_org_id_idx on public.memberships (org_id);
create index audit_logs_org_id_idx on public.audit_logs (org_id);
create index audit_logs_actor_user_id_idx on public.audit_logs (actor_user_id);
create index oauth_connections_org_id_idx on public.oauth_connections (org_id);
create index webhook_events_org_id_idx on public.webhook_events (org_id);
create index sources_org_id_idx on public.sources (org_id);
create index mentions_org_id_idx on public.mentions (org_id);
create index mentions_source_id_idx on public.mentions (source_id);
create index mentions_org_id_published_at_idx on public.mentions (org_id, published_at desc);
create index mentions_search_vector_idx on public.mentions using gin (search_vector);
create index sync_runs_org_id_idx on public.sync_runs (org_id);
create index sync_runs_source_id_idx on public.sync_runs (source_id);

alter table public.organizations enable row level security;
alter table public.memberships enable row level security;
alter table public.audit_logs enable row level security;
alter table public.oauth_connections enable row level security;
alter table public.webhook_events enable row level security;
alter table public.sources enable row level security;
alter table public.mentions enable row level security;
alter table public.sync_runs enable row level security;
alter table pgmq.q_jobs enable row level security;
alter table pgmq.a_jobs enable row level security;

revoke all on table public.organizations from anon, authenticated;
revoke all on table public.memberships from anon, authenticated;
revoke all on table public.audit_logs from anon, authenticated;
revoke all on table public.oauth_connections from anon, authenticated;
revoke all on table public.webhook_events from anon, authenticated;
revoke all on table public.sources from anon, authenticated;
revoke all on table public.mentions from anon, authenticated;
revoke all on table public.sync_runs from anon, authenticated;

grant select, insert, update, delete on table public.organizations to service_role;
grant select, insert, update, delete on table public.memberships to service_role;
grant select, insert, update, delete on table public.audit_logs to service_role;
grant select, insert, update, delete on table public.oauth_connections to service_role;
grant select, insert, update, delete on table public.webhook_events to service_role;
grant select, insert, update, delete on table public.sources to service_role;
grant select, insert, update, delete on table public.mentions to service_role;
grant select, insert, update, delete on table public.sync_runs to service_role;

grant usage, select on all sequences in schema public to service_role;
