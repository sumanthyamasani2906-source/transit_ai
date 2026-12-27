(function () {
    function isCoordinate(coordinates) {
        if (!Array.isArray(coordinates) || coordinates.length < 2) return false;
        const longitudeValue = coordinates[0];
        const latitudeValue = coordinates[1];
        if (
            (typeof longitudeValue !== 'number' && typeof longitudeValue !== 'string')
            || (typeof latitudeValue !== 'number' && typeof latitudeValue !== 'string')
            || (typeof longitudeValue === 'string' && !longitudeValue.trim())
            || (typeof latitudeValue === 'string' && !latitudeValue.trim())
        ) return false;

        const longitude = Number(longitudeValue);
        const latitude = Number(latitudeValue);
        return Number.isFinite(longitude)
            && Number.isFinite(latitude)
            && -180 <= longitude && longitude <= 180
            && -90 <= latitude && latitude <= 90;
    }

    function getSavedRouteStops(bus) {
        if (!bus || !Array.isArray(bus.routeStops) || bus.routeStops.length < 2) return null;
        const routeStops = bus.routeStops.map(stop => {
            if (!stop || typeof stop.name !== 'string' || !stop.name.trim() || !isCoordinate(stop.coordinates)) {
                return null;
            }
            return {
                name: stop.name.trim(),
                coordinates: [Number(stop.coordinates[0]), Number(stop.coordinates[1])]
            };
        });
        return routeStops.every(Boolean) ? routeStops : null;
    }

    function getNextStopIndex(currentCoordinates, routeCoordinates) {
        if (!isCoordinate(currentCoordinates) || !Array.isArray(routeCoordinates) || routeCoordinates.length < 2) {
            return -1;
        }

        // The endpoint of the nearest ordered route segment is the next stop.
        const referenceLatitude = Number(currentCoordinates[1]) * Math.PI / 180;
        const longitudeScale = 111320 * Math.cos(referenceLatitude);
        const project = coordinates => [
            Number(coordinates[0]) * longitudeScale,
            Number(coordinates[1]) * 110574
        ];
        const current = project(currentCoordinates);
        let closestDistanceSquared = Infinity;
        let closestSegmentIndex = -1;

        for (let index = 0; index < routeCoordinates.length - 1; index += 1) {
            const startCoordinates = routeCoordinates[index];
            const endCoordinates = routeCoordinates[index + 1];
            if (!isCoordinate(startCoordinates) || !isCoordinate(endCoordinates)) continue;

            const start = project(startCoordinates);
            const end = project(endCoordinates);
            const segmentX = end[0] - start[0];
            const segmentY = end[1] - start[1];
            const segmentLengthSquared = segmentX * segmentX + segmentY * segmentY;
            if (segmentLengthSquared < 1) continue;

            const projection = Math.max(0, Math.min(1,
                ((current[0] - start[0]) * segmentX + (current[1] - start[1]) * segmentY)
                / segmentLengthSquared
            ));
            const distanceX = current[0] - (start[0] + projection * segmentX);
            const distanceY = current[1] - (start[1] + projection * segmentY);
            const distanceSquared = distanceX * distanceX + distanceY * distanceY;

            if (
                distanceSquared < closestDistanceSquared - 1
                || (Math.abs(distanceSquared - closestDistanceSquared) <= 1 && index > closestSegmentIndex)
            ) {
                closestDistanceSquared = distanceSquared;
                closestSegmentIndex = index;
            }
        }

        return closestSegmentIndex < 0
            ? -1
            : Math.min(closestSegmentIndex + 1, routeCoordinates.length - 1);
    }

    window.TransitRouteProgress = Object.freeze({ getNextStopIndex, getSavedRouteStops });
})();
