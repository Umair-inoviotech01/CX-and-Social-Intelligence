-- Listening queries, match results, and per-mention sentiment.
-- Every table is org-scoped, RLS-enabled, and closed to browser roles.

create table if not exists public.listening_queries (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  name text not null,
  query_text text not null,
  tsquery text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint listening_queries_org_name_unique unique (org_id, name)
);

create table if not exists public.query_matches (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  query_id bigint not null references public.listening_queries (id) on delete cascade,
  mention_id bigint references public.mentions (id) on delete cascade,
  asset_id bigint references public.media_assets (id) on delete cascade,
  matched_in text not null,
  created_at timestamptz not null default now(),
  constraint query_matches_matched_in_check
    check (matched_in in ('mention', 'ocr', 'transcript')),
  constraint query_matches_target_check
    check (mention_id is not null or asset_id is not null)
);

create unique index if not exists query_matches_mention_unique
  on public.query_matches (org_id, query_id, mention_id, matched_in)
  where mention_id is not null;

create unique index if not exists query_matches_asset_unique
  on public.query_matches (org_id, query_id, asset_id, matched_in)
  where mention_id is null and asset_id is not null;

alter table public.mentions
  add column if not exists sentiment_label text,
  add column if not exists sentiment_score numeric,
  add column if not exists sentiment_topic text,
  add column if not exists sentiment_provider text,
  add column if not exists sentiment_corrected boolean not null default false;

alter table public.mentions
  drop constraint if exists mentions_sentiment_label_check;

alter table public.mentions
  add constraint mentions_sentiment_label_check
    check (
      sentiment_label is null
      or sentiment_label in ('positive', 'neutral', 'negative')
    );

create index if not exists listening_queries_org_id_idx on public.listening_queries (org_id);
create index if not exists query_matches_org_id_idx on public.query_matches (org_id);
create index if not exists query_matches_query_id_idx on public.query_matches (query_id);
create index if not exists query_matches_mention_id_idx on public.query_matches (mention_id);
create index if not exists mentions_org_sentiment_idx on public.mentions (org_id, sentiment_label);

alter table public.listening_queries enable row level security;
alter table public.query_matches enable row level security;

revoke all on table public.listening_queries from anon, authenticated;
revoke all on table public.query_matches from anon, authenticated;

grant select, insert, update, delete on table public.listening_queries to service_role;
grant select, insert, update, delete on table public.query_matches to service_role;
grant usage, select on all sequences in schema public to service_role;
