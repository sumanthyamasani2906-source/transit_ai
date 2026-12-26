create table if not exists public.buses (
    id uuid primary key default gen_random_uuid(),
    bus_number text not null unique,
    number_plate text,
    driver_name text,
    driver_mobile text,
    password_hash text not null,
    source text,
    destination text,
    stops jsonb not null default '[]'::jsonb,
    status text not null default 'inactive'
        check (status in ('active', 'inactive', 'maintenance')),
    current_lat double precision,
    current_lon double precision,
    available_seats integer,
    total_seats integer,
    visible_people_count integer,
    crowd_level text,
    weather text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

alter table public.buses add column if not exists current_lat double precision;
alter table public.buses add column if not exists current_lon double precision;
alter table public.buses add column if not exists available_seats integer;
alter table public.buses add column if not exists total_seats integer;
alter table public.buses add column if not exists visible_people_count integer;
alter table public.buses add column if not exists crowd_level text;
alter table public.buses add column if not exists weather text;

alter table public.buses enable row level security;

create or replace function public.set_bus_updated_at()
returns trigger
language plpgsql
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

drop trigger if exists buses_set_updated_at on public.buses;
create trigger buses_set_updated_at
before update on public.buses
for each row execute function public.set_bus_updated_at();
