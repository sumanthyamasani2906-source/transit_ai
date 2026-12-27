window.BusAPI = {
    async request(url, options = {}) {
        const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
        const loggedInBus = JSON.parse(localStorage.getItem('loggedInBus') || 'null');
        if (loggedInBus?.driverToken) headers.Authorization = `Bearer ${loggedInBus.driverToken}`;

        const response = await fetch(url, { ...options, headers });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'The bus service request failed.');
        return result;
    },

    list() {
        return this.request('/api/buses');
    },

    findByNumber(busNumber) {
        return this.request(`/api/buses/search?busNumber=${encodeURIComponent(busNumber)}`);
    },

    listPassengerServices() {
        return this.request('/api/passenger/services');
    },

    searchPassengerSchedules(origin, destination, departureStart, departureEnd) {
        const query = new URLSearchParams({ origin, destination, departureStart, departureEnd });
        return this.request(`/api/passenger/schedules?${query}`);
    },

    listPassengerBookings() {
        return this.request('/api/passenger/bookings');
    },

    createPassengerBooking(booking) {
        return this.request('/api/passenger/bookings', {
            method: 'POST',
            body: JSON.stringify(booking)
        });
    },

    listAdminSchedules() {
        return this.request('/api/admin/schedules');
    },

    createAdminSchedule(schedule) {
        return this.request('/api/admin/schedules', {
            method: 'POST',
            body: JSON.stringify(schedule)
        });
    },

    get(objectId) {
        return this.request(`/api/buses/${encodeURIComponent(objectId)}`);
    },

    create(bus) {
        return this.request('/api/buses', {
            method: 'POST',
            body: JSON.stringify(bus)
        });
    },

    update(objectId, fields) {
        return this.request(`/api/buses/${encodeURIComponent(objectId)}`, {
            method: 'PATCH',
            body: JSON.stringify(fields)
        });
    },

    async driverLogin(busNumber, password) {
        const result = await this.request('/api/driver_login', {
            method: 'POST',
            body: JSON.stringify({ busNumber, password })
        });
        return result;
    }
};
