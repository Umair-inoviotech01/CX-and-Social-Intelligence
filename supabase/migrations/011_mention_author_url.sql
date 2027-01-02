-- Author profile URLs for Stack Exchange CC BY-SA attribution.

alter table public.mentions
  add column if not exists author_url text;
