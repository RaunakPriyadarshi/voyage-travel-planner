create table public.ai_usage (
  user_id uuid references auth.users(id) on delete cascade,
  day date default current_date,
  n int not null default 1,
  primary key (user_id, day)
);
alter table public.ai_usage enable row level security;
revoke all on public.ai_usage from anon, authenticated;

create function public.use_quota() returns boolean
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.ai_usage as u (user_id) values (auth.uid())
  on conflict (user_id, day) do update set n = u.n + 1 where u.n < 20;
  return found;
end $$;
revoke execute on function public.use_quota() from public, anon;
grant execute on function public.use_quota() to authenticated;
