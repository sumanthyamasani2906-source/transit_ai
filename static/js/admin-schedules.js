document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('schedule-create-form');
    const busSelect = document.getElementById('schedule-bus');
    const departureInput = document.getElementById('schedule-departure');
    const capacityInput = document.getElementById('schedule-capacity');
    const formMessage = document.getElementById('schedule-form-message');
    const createButton = document.getElementById('schedule-create-button');
    const scheduleList = document.getElementById('schedule-list');
    const activeBuses = [];

    const setMessage = (message, isError = false) => {
        formMessage.textContent = message;
        formMessage.className = `text-sm sm:col-span-2 ${isError ? 'text-red-700' : 'text-slate-600'}`;
    };
    const formatDeparture = departure => new Intl.DateTimeFormat(undefined, {
        dateStyle: 'medium',
        timeStyle: 'short'
    }).format(new Date(departure));
    const makeCell = value => {
        const cell = document.createElement('td');
        cell.className = 'p-3';
        cell.textContent = value;
        return cell;
    };

    const loadSchedules = async () => {
        scheduleList.replaceChildren();
        try {
            const schedules = await BusAPI.listAdminSchedules();
            if (!Array.isArray(schedules)) throw new Error('The schedule service returned an invalid response.');
            if (!schedules.length) {
                const row = document.createElement('tr');
                const cell = makeCell('No departures have been scheduled.');
                cell.colSpan = 5;
                cell.className += ' text-center text-slate-500';
                row.appendChild(cell);
                scheduleList.appendChild(row);
                return;
            }
            schedules.forEach(schedule => {
                const row = document.createElement('tr');
                row.className = 'border-b border-slate-100';
                row.append(
                    makeCell(schedule.busNumber || '—'),
                    makeCell(`${schedule.source || ''} → ${schedule.destination || ''}`),
                    makeCell(formatDeparture(schedule.departureAt)),
                    makeCell(`${Math.max(0, schedule.seatCapacity - schedule.bookedSeatCount)} / ${schedule.seatCapacity}`),
                    makeCell(schedule.status)
                );
                scheduleList.appendChild(row);
            });
        } catch (error) {
            const row = document.createElement('tr');
            const cell = makeCell(error.message || 'Could not load scheduled departures.');
            cell.colSpan = 5;
            cell.className += ' text-center text-red-700';
            row.appendChild(cell);
            scheduleList.appendChild(row);
        }
    };

    const loadBuses = async () => {
        try {
            const buses = await BusAPI.list();
            if (!Array.isArray(buses)) throw new Error('The bus service returned an invalid response.');
            activeBuses.splice(0, activeBuses.length, ...buses.filter(bus => bus.status === 'active'));
            busSelect.replaceChildren();
            const prompt = document.createElement('option');
            prompt.value = '';
            prompt.textContent = activeBuses.length ? 'Select an active bus' : 'No active buses available';
            busSelect.appendChild(prompt);
            activeBuses.forEach(bus => {
                const option = document.createElement('option');
                option.value = bus.objectId;
                option.textContent = `${bus.busNumber} — ${bus.source || 'Route not set'} to ${bus.destination || 'Route not set'}`;
                busSelect.appendChild(option);
            });
            busSelect.disabled = activeBuses.length === 0;
            createButton.disabled = activeBuses.length === 0;
        } catch (error) {
            busSelect.replaceChildren();
            const option = document.createElement('option');
            option.value = '';
            option.textContent = error.message || 'Could not load buses.';
            busSelect.appendChild(option);
            busSelect.disabled = true;
            createButton.disabled = true;
        }
    };

    busSelect.addEventListener('change', () => {
        const bus = activeBuses.find(item => item.objectId === busSelect.value);
        const totalSeats = Number(bus?.totalSeats);
        capacityInput.max = Number.isInteger(totalSeats) && totalSeats > 0 ? String(Math.min(totalSeats, 250)) : '250';
        capacityInput.value = Number.isInteger(totalSeats) && totalSeats > 0 ? String(totalSeats) : '';
    });

    form.addEventListener('submit', async event => {
        event.preventDefault();
        const departure = new Date(departureInput.value);
        if (!Number.isFinite(departure.getTime())) {
            setMessage('Enter a valid departure date and time.', true);
            return;
        }
        createButton.disabled = true;
        setMessage('Adding departure…');
        try {
            await BusAPI.createAdminSchedule({
                busId: busSelect.value,
                departureAt: departure.toISOString(),
                seatCapacity: Number(capacityInput.value)
            });
            setMessage('Departure added. Passengers can now search and reserve its seats.');
            form.reset();
            capacityInput.max = '250';
            await loadSchedules();
        } catch (error) {
            setMessage(error.message || 'Could not add this departure.', true);
        } finally {
            createButton.disabled = activeBuses.length === 0;
        }
    });

    document.getElementById('schedule-refresh-button').addEventListener('click', loadSchedules);
    document.getElementById('schedule-admin-logout').addEventListener('click', async event => {
        event.preventDefault();
        try {
            await fetch('/admin_logout', { method: 'POST' });
        } finally {
            window.location.href = '/';
        }
    });

    const now = new Date();
    now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
    departureInput.min = now.toISOString().slice(0, 16);
    Promise.all([loadBuses(), loadSchedules()]);
});
