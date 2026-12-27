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
    route_stops jsonb not null default '[]'::jsonb,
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
alter table public.buses add column if not exists route_stops jsonb not null default '[]'::jsonb;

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

create table if not exists public.bus_schedules (
    id uuid primary key default gen_random_uuid(),
    bus_id uuid not null references public.buses(id) on delete restrict,
    departure_at timestamptz not null,
    seat_capacity integer not null check (seat_capacity between 1 and 250),
    status text not null default 'scheduled'
        check (status in ('scheduled', 'cancelled')),
    created_at timestamptz not null default now(),
    unique (bus_id, departure_at)
);

create index if not exists bus_schedules_departure_at_idx
    on public.bus_schedules (departure_at);

create table if not exists public.passenger_bookings (
    id uuid primary key default gen_random_uuid(),
    booking_reference text not null unique
        default upper(substr(replace(gen_random_uuid()::text, '-', ''), 1, 10)),
    schedule_id uuid not null references public.bus_schedules(id) on delete restrict,
    passenger_id text not null,
    passenger_email text not null,
    passenger_name text not null,
    passenger_phone text not null,
    status text not null default 'reserved'
        check (status in ('reserved', 'cancelled')),
    created_at timestamptz not null default now()
);

create index if not exists passenger_bookings_passenger_created_idx
    on public.passenger_bookings (passenger_id, created_at desc);

create table if not exists public.booking_seats (
    schedule_id uuid not null references public.bus_schedules(id) on delete restrict,
    booking_id uuid not null references public.passenger_bookings(id) on delete restrict,
    seat_number integer not null check (seat_number > 0),
    primary key (schedule_id, seat_number)
);

alter table public.bus_schedules enable row level security;
alter table public.passenger_bookings enable row level security;
alter table public.booking_seats enable row level security;

grant all on public.bus_schedules, public.passenger_bookings, public.booking_seats to service_role;

create or replace function public.reserve_bus_seats(
    p_passenger_id text,
    p_passenger_email text,
    p_schedule_id uuid,
    p_passenger_name text,
    p_passenger_phone text,
    p_seat_numbers integer[]
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
    schedule_row record;
    booking_row public.passenger_bookings%rowtype;
begin
    if nullif(trim(p_passenger_id), '') is null
        or nullif(trim(p_passenger_email), '') is null
        or nullif(trim(p_passenger_name), '') is null
        or nullif(trim(p_passenger_phone), '') is null
        or p_seat_numbers is null
        or cardinality(p_seat_numbers) = 0
        or cardinality(p_seat_numbers) > 6
    then
        raise exception 'Passenger details and between one and six seats are required.'
            using errcode = '22023';
    end if;

    select
        trip.id,
        trip.departure_at,
        trip.seat_capacity,
        trip.status as schedule_status,
        fleet_bus.bus_number,
        fleet_bus.status as bus_status
    into schedule_row
    from public.bus_schedules as trip
    join public.buses as fleet_bus on fleet_bus.id = trip.bus_id
    where trip.id = p_schedule_id
    for update of trip, fleet_bus;

    if not found then
        raise exception 'This departure is no longer available.'
            using errcode = '23505';
    end if;

    if schedule_row.schedule_status <> 'scheduled'
        or schedule_row.departure_at <= now()
        or schedule_row.bus_status <> 'active'
    then
        raise exception 'This departure is no longer available.'
            using errcode = '23505';
    end if;

    if exists (
        select 1
        from unnest(p_seat_numbers) as requested_seat(seat_number)
        where requested_seat.seat_number < 1
            or requested_seat.seat_number > schedule_row.seat_capacity
    ) or cardinality(p_seat_numbers) <> (
        select count(distinct requested_seat.seat_number)
        from unnest(p_seat_numbers) as requested_seat(seat_number)
    ) then
        raise exception 'The selected seats are invalid.'
            using errcode = '22023';
    end if;

    insert into public.passenger_bookings (
        schedule_id,
        passenger_id,
        passenger_email,
        passenger_name,
        passenger_phone
    )
    values (
        p_schedule_id,
        p_passenger_id,
        p_passenger_email,
        trim(p_passenger_name),
        trim(p_passenger_phone)
    )
    returning * into booking_row;

    insert into public.booking_seats (schedule_id, booking_id, seat_number)
    select p_schedule_id, booking_row.id, requested_seat.seat_number
    from unnest(p_seat_numbers) as requested_seat(seat_number);

    return jsonb_build_object(
        'bookingId', booking_row.id,
        'bookingReference', booking_row.booking_reference,
        'scheduleId', p_schedule_id,
        'departureAt', schedule_row.departure_at,
        'busNumber', schedule_row.bus_number,
        'passengerName', booking_row.passenger_name,
        'seatNumbers', p_seat_numbers,
        'status', booking_row.status
    );
end;
$$;

revoke all on function public.reserve_bus_seats(text, text, uuid, text, text, integer[]) from public, anon, authenticated;
grant execute on function public.reserve_bus_seats(text, text, uuid, text, text, integer[]) to service_role;
