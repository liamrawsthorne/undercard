-- Undercard accounts.
-- Run this once in the Supabase SQL editor (or as a migration). It is safe to run again.
--
-- One row per person: the artists and venues they've saved, the artists they listen to,
-- and their travel profile (a place rounded to about 100 metres, how they get about, their
-- station). Row-level security means each signed-in person can only read and change their
-- own row, which is why the site can carry the project's public key.

create table if not exists public.user_data (
  user_id    uuid primary key default auth.uid() references auth.users (id) on delete cascade,
  saved      jsonb not null default '{}'::jsonb,
  likes      jsonb not null default '[]'::jsonb,
  profile    jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now(),
  -- Keeps any one account small: a few thousand saves is plenty.
  constraint user_data_size check (pg_column_size(saved) + pg_column_size(likes) + pg_column_size(profile) < 200000)
);

alter table public.user_data enable row level security;

drop policy if exists "Read own data" on public.user_data;
drop policy if exists "Add own data" on public.user_data;
drop policy if exists "Change own data" on public.user_data;
drop policy if exists "Delete own data" on public.user_data;

create policy "Read own data" on public.user_data
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "Add own data" on public.user_data
  for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "Change own data" on public.user_data
  for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "Delete own data" on public.user_data
  for delete to authenticated using ((select auth.uid()) = user_id);

revoke all on public.user_data from anon;
grant select, insert, update, delete on public.user_data to authenticated;

-- Lets a signed-in person delete their account. Their row above goes with it (on delete cascade).
create or replace function public.delete_my_account()
returns void
language sql
security definer
set search_path = ''
as $$
  delete from auth.users where id = (select auth.uid());
$$;

revoke all on function public.delete_my_account() from public, anon;
grant execute on function public.delete_my_account() to authenticated;
