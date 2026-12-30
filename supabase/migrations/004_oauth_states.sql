-- Short-lived Google OAuth state values. The callback checks the stored state
-- before exchanging an authorization code. Tokens themselves stay in oauth_connections.

create table public.oauth_states (
  state text primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  user_id text,
  expires_at timestamptz not null,
  created_at timestamptz not null default now()
);

create index oauth_states_org_id_idx on public.oauth_states (org_id);
create index oauth_states_expires_at_idx on public.oauth_states (expires_at);

alter table public.oauth_states enable row level security;

revoke all on table public.oauth_states from anon, authenticated;
grant select, insert, update, delete on table public.oauth_states to service_role;
