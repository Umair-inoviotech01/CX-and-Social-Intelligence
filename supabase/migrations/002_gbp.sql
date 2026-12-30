-- Google Business Profile tables: locations, listings, reviews, metrics, ranks.
-- Every table is org-scoped, RLS-enabled, and closed to browser roles.

create table public.locations (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  google_name text not null,
  parent_id bigint references public.locations (id) on delete set null,
  level text not null,
  title text not null,
  address text,
  phone text,
  website text,
  hours jsonb not null default '{}'::jsonb,
  category text,
  description text,
  lat double precision,
  lng double precision,
  verified boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint locations_level_check
    check (level in ('brand', 'region', 'store')),
  constraint locations_org_google_name_unique unique (org_id, google_name)
);

create table public.master_listings (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  location_id bigint not null references public.locations (id) on delete cascade,
  title text not null,
  address text,
  phone text,
  website text,
  hours jsonb not null default '{}'::jsonb,
  category text,
  description text,
  lat double precision,
  lng double precision,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint master_listings_location_unique unique (location_id)
);

create table public.reviews (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  google_name text not null,
  location_id bigint not null references public.locations (id) on delete cascade,
  rating integer not null,
  comment text,
  author text,
  created_at timestamptz not null default now(),
  status text not null default 'new',
  constraint reviews_rating_check check (rating between 1 and 5),
  constraint reviews_org_google_name_unique unique (org_id, google_name)
);

create table public.review_replies (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  review_id bigint not null references public.reviews (id) on delete cascade,
  text text not null,
  state text not null default 'pending',
  user_id uuid references auth.users (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint review_replies_state_check
    check (state in ('pending', 'approved', 'rejected', 'failed'))
);

create table public.daily_metrics (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  location_id bigint not null references public.locations (id) on delete cascade,
  date date not null,
  metric text not null,
  value numeric not null,
  constraint daily_metrics_location_date_metric_unique unique (location_id, date, metric)
);

create table public.listing_changes (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  location_id bigint not null references public.locations (id) on delete cascade,
  old jsonb not null default '{}'::jsonb,
  new jsonb not null default '{}'::jsonb,
  mask text,
  status text not null default 'draft',
  created_by uuid references auth.users (id) on delete set null,
  approved_by uuid references auth.users (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint listing_changes_status_check
    check (status in ('draft', 'pending', 'approved', 'rejected', 'published', 'failed'))
);

create table public.rank_keywords (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  location_id bigint not null references public.locations (id) on delete cascade,
  keyword text not null,
  created_at timestamptz not null default now(),
  constraint rank_keywords_location_keyword_unique unique (location_id, keyword)
);

create table public.rank_results (
  id bigint generated always as identity primary key,
  org_id bigint not null references public.organizations (id) on delete cascade,
  keyword_id bigint not null references public.rank_keywords (id) on delete cascade,
  lat double precision,
  lng double precision,
  rank integer,
  checked_at timestamptz not null default now(),
  source text
);

create index locations_org_id_idx on public.locations (org_id);
create index locations_parent_id_idx on public.locations (parent_id);
create index master_listings_org_id_idx on public.master_listings (org_id);
create index master_listings_location_id_idx on public.master_listings (location_id);
create index reviews_org_id_idx on public.reviews (org_id);
create index reviews_location_id_idx on public.reviews (location_id);
create index review_replies_org_id_idx on public.review_replies (org_id);
create index review_replies_review_id_idx on public.review_replies (review_id);
create index review_replies_user_id_idx on public.review_replies (user_id);
create index daily_metrics_org_id_idx on public.daily_metrics (org_id);
create index daily_metrics_location_id_idx on public.daily_metrics (location_id);
create index daily_metrics_org_id_date_idx on public.daily_metrics (org_id, date desc);
create index listing_changes_org_id_idx on public.listing_changes (org_id);
create index listing_changes_location_id_idx on public.listing_changes (location_id);
create index listing_changes_created_by_idx on public.listing_changes (created_by);
create index listing_changes_approved_by_idx on public.listing_changes (approved_by);
create index rank_keywords_org_id_idx on public.rank_keywords (org_id);
create index rank_keywords_location_id_idx on public.rank_keywords (location_id);
create index rank_results_org_id_idx on public.rank_results (org_id);
create index rank_results_keyword_id_idx on public.rank_results (keyword_id);
create index rank_results_org_id_checked_at_idx on public.rank_results (org_id, checked_at desc);

alter table public.locations enable row level security;
alter table public.master_listings enable row level security;
alter table public.reviews enable row level security;
alter table public.review_replies enable row level security;
alter table public.daily_metrics enable row level security;
alter table public.listing_changes enable row level security;
alter table public.rank_keywords enable row level security;
alter table public.rank_results enable row level security;

revoke all on table public.locations from anon, authenticated;
revoke all on table public.master_listings from anon, authenticated;
revoke all on table public.reviews from anon, authenticated;
revoke all on table public.review_replies from anon, authenticated;
revoke all on table public.daily_metrics from anon, authenticated;
revoke all on table public.listing_changes from anon, authenticated;
revoke all on table public.rank_keywords from anon, authenticated;
revoke all on table public.rank_results from anon, authenticated;

grant select, insert, update, delete on table public.locations to service_role;
grant select, insert, update, delete on table public.master_listings to service_role;
grant select, insert, update, delete on table public.reviews to service_role;
grant select, insert, update, delete on table public.review_replies to service_role;
grant select, insert, update, delete on table public.daily_metrics to service_role;
grant select, insert, update, delete on table public.listing_changes to service_role;
grant select, insert, update, delete on table public.rank_keywords to service_role;
grant select, insert, update, delete on table public.rank_results to service_role;

grant usage, select on all sequences in schema public to service_role;
