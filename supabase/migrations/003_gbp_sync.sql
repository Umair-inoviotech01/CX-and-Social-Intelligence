-- Allow sync_runs to record GBP syncs that are not tied to a mention source.

alter table public.sync_runs
  alter column source_id drop not null;

alter table public.sync_runs
  add column if not exists kind text not null default 'source';

alter table public.sync_runs
  drop constraint if exists sync_runs_kind_check;

alter table public.sync_runs
  add constraint sync_runs_kind_check
  check (kind in ('source', 'gbp'));

create index if not exists sync_runs_org_id_kind_idx
  on public.sync_runs (org_id, kind);
