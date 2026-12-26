create table public.trips (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  title text not null,
  trip jsonb not null,
  plan jsonb not null,
  share_token uuid unique,
  created_at timestamptz not null default now()
);
alter table public.trips enable row level security;
create policy own_trips on public.trips for all to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());
revoke all on public.trips from anon;
grant select, insert, update, delete on public.trips to authenticated;

create function public.get_shared_trip(token uuid) returns json
language sql security definer set search_path = '' as $$
  select json_build_object('title', title, 'plan', plan)
  from public.trips where share_token = token
$$;
grant execute on function public.get_shared_trip(uuid) to anon, authenticated;
