# app.py
# Import necessary modules
from flask import Flask, render_template, request, jsonify, make_response, session, redirect, url_for
import base64
import binascii
from functools import wraps
import hmac
import math
import os
import re # Import the regular expressions module
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
import requests
from werkzeug.security import check_password_hash, generate_password_hash

# Initialize the Flask application
app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "").lower() in {"1", "true", "yes"},
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)
ADMIN_EMAILS = {
    email.strip().lower()
    for email in os.getenv("ADMIN_EMAILS", "yanamalaphanindrareddy@gmail.com").split(",")
    if email.strip()
}
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")
_driver_token_serializer = URLSafeTimedSerializer(app.secret_key, salt="driver-api")
_person_detector = None
_place_search_lock = threading.Lock()
_place_search_cache = {}
_place_reverse_cache = {}
_last_place_search_at = 0.0


@app.context_processor
def inject_frontend_api_keys():
    return {
        "OPENWEATHER_API_KEY": os.getenv("OPENWEATHER_API_KEY", ""),
    }

BUS_FIELDS = {
    "busNumber": "bus_number",
    "numberPlate": "number_plate",
    "driverName": "driver_name",
    "driverMobile": "driver_mobile",
    "currentLat": "current_lat",
    "currentLon": "current_lon",
    "availableSeats": "available_seats",
    "totalSeats": "total_seats",
    "visiblePeopleCount": "visible_people_count",
    "crowdLevel": "crowd_level",
    "weather": "weather",
    "source": "source",
    "destination": "destination",
    "routeStops": "route_stops",
    "status": "status",
}
DRIVER_EDITABLE_FIELDS = {
    "currentLat", "currentLon", "availableSeats", "totalSeats",
    "visiblePeopleCount", "crowdLevel", "weather",
}


class SupabaseNotConfigured(Exception):
    pass


class SupabaseRequestError(Exception):
    pass


class SupabaseConflict(Exception):
    pass


class SupabaseAuthNotConfigured(Exception):
    pass


SUPABASE_TABLES = frozenset({
    "buses",
    "bus_schedules",
    "passenger_bookings",
    "booking_seats",
})


def _supabase_table_request(table, method, *, params=None, payload=None):
    if table not in SUPABASE_TABLES:
        raise ValueError("Unsupported Supabase table.")
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise SupabaseNotConfigured

    headers = {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }
    if method in {"POST", "PATCH"}:
        headers["Prefer"] = "return=representation"

    response = requests.request(
        method,
        f"{SUPABASE_URL}/rest/v1/{table}",
        headers=headers,
        params=params,
        json=payload,
        timeout=15,
    )
    if response.status_code == 409:
        raise SupabaseConflict
    if not response.ok:
        app.logger.error("Supabase returned HTTP %s: %s", response.status_code, response.text)
        raise SupabaseRequestError("Supabase rejected the request.")
    if response.status_code == 204 or not response.content:
        return []
    return response.json()


def _supabase_request(method, *, params=None, payload=None):
    return _supabase_table_request("buses", method, params=params, payload=payload)


def _supabase_rpc_request(function_name, payload):
    if function_name != "reserve_bus_seats":
        raise ValueError("Unsupported Supabase function.")
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise SupabaseNotConfigured

    response = requests.post(
        f"{SUPABASE_URL}/rest/v1/rpc/{function_name}",
        headers={
            "apikey": SUPABASE_SERVICE_ROLE_KEY,
            "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=15,
    )
    if response.status_code == 409:
        raise SupabaseConflict
    if not response.ok:
        app.logger.error("Supabase RPC returned HTTP %s: %s", response.status_code, response.text)
        raise SupabaseRequestError("Supabase rejected the reservation request.")
    if response.status_code == 204 or not response.content:
        return None
    return response.json()


def _supabase_auth_request(endpoint, payload):
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise SupabaseAuthNotConfigured

    return requests.post(
        f"{SUPABASE_URL}/auth/v1/{endpoint}",
        headers={
            "apikey": SUPABASE_ANON_KEY,
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=15,
    )


def _search_places(query):
    global _last_place_search_at
    cache_key = query.casefold()
    now = time.monotonic()
    with _place_search_lock:
        cached = _place_search_cache.get(cache_key)
        if cached and cached[0] > now:
            return cached[1]

        wait = 1.0 - (now - _last_place_search_at)
        if wait > 0:
            time.sleep(wait)
        _last_place_search_at = time.monotonic()
        try:
            response = requests.get(
                "https://nominatim.openstreetmap.org/search",
                params={
                    "q": query,
                    "format": "jsonv2",
                    "addressdetails": "1",
                    "countrycodes": "in",
                    "limit": "6",
                },
                headers={"User-Agent": "TransitAI/1.0 (+https://ai-smart-bus-ofn1.onrender.com)"},
                timeout=15,
            )
            response.raise_for_status()
            results = response.json()
        except requests.RequestException:
            app.logger.warning("Nominatim place search failed; trying Open-Meteo geocoding", exc_info=True)
            response = requests.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={
                    "name": query,
                    "count": "6",
                    "language": "en",
                    "format": "json",
                    "countryCode": "IN",
                },
                timeout=15,
            )
            response.raise_for_status()
            fallback_result = response.json()
            fallback_places = fallback_result.get("results", []) if isinstance(fallback_result, dict) else None
            if not isinstance(fallback_places, list):
                raise ValueError("Fallback place search service returned an invalid response")
            results = [
                {
                    "name": place.get("name"),
                    "display_name": ", ".join(
                        part for part in (
                            place.get("name"),
                            place.get("admin2"),
                            place.get("admin1"),
                            place.get("country"),
                        ) if isinstance(part, str) and part
                    ),
                    "lon": place.get("longitude"),
                    "lat": place.get("latitude"),
                }
                for place in fallback_places
                if (
                    isinstance(place, dict)
                    and isinstance(place.get("country_code"), str)
                    and place["country_code"].upper() == "IN"
                )
            ]
        if not isinstance(results, list):
            raise ValueError("Place search service returned an invalid response")

        places = []
        for result in results:
            if not isinstance(result, dict):
                continue
            try:
                coordinates = [float(result["lon"]), float(result["lat"])]
            except (KeyError, TypeError, ValueError):
                continue
            if not all(math.isfinite(value) for value in coordinates):
                continue
            if not (-180 <= coordinates[0] <= 180 and -90 <= coordinates[1] <= 90):
                continue
            display_name = result.get("display_name")
            if not isinstance(display_name, str):
                display_name = ""
            name = result.get("name")
            if not isinstance(name, str) or not name:
                name = display_name.split(",", 1)[0]
            if not name:
                continue
            places.append({
                "name": name,
                "label": display_name or name,
                "coordinates": coordinates,
            })

        if len(_place_search_cache) >= 300:
            expired = [key for key, value in _place_search_cache.items() if value[0] <= time.monotonic()]
            for key in expired:
                _place_search_cache.pop(key, None)
            if len(_place_search_cache) >= 300:
                _place_search_cache.pop(next(iter(_place_search_cache)))
        _place_search_cache[cache_key] = (time.monotonic() + 600, places)
        return places


def _reverse_place_name(latitude, longitude):
    global _last_place_search_at
    cache_key = f"{latitude:.3f},{longitude:.3f}"
    now = time.monotonic()
    with _place_search_lock:
        cached = _place_reverse_cache.get(cache_key)
        if cached and cached[0] > now:
            return cached[1]

        wait = 1.0 - (now - _last_place_search_at)
        if wait > 0:
            time.sleep(wait)
        _last_place_search_at = time.monotonic()
        response = requests.get(
            "https://nominatim.openstreetmap.org/reverse",
            params={
                "lat": latitude,
                "lon": longitude,
                "format": "jsonv2",
                "addressdetails": "1",
                "zoom": "10",
            },
            headers={"User-Agent": "TransitAI/1.0 (+https://ai-smart-bus-ofn1.onrender.com)"},
            timeout=15,
        )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Reverse place search service returned an invalid response")
        address = result.get("address")
        if not isinstance(address, dict):
            address = {}
        name = next(
            (
                address[key]
                for key in ("city", "town", "village", "municipality", "county", "state_district")
                if isinstance(address.get(key), str) and address[key]
            ),
            None,
        )
        if name is None and isinstance(result.get("display_name"), str):
            name = result["display_name"].split(",", 1)[0] or None

        if len(_place_reverse_cache) >= 300:
            expired = [key for key, value in _place_reverse_cache.items() if value[0] <= time.monotonic()]
            for key in expired:
                _place_reverse_cache.pop(key, None)
            if len(_place_reverse_cache) >= 300:
                _place_reverse_cache.pop(next(iter(_place_reverse_cache)))
        _place_reverse_cache[cache_key] = (time.monotonic() + 600, name)
        return name


def _bus_from_database(row):
    bus = {api_field: row.get(db_field) for api_field, db_field in BUS_FIELDS.items()}
    if not isinstance(bus["routeStops"], list):
        bus["routeStops"] = []
    bus.update({
        "objectId": str(row["id"]),
        "updated": row.get("updated_at"),
    })
    for index, stop in enumerate(row.get("stops") or [], start=1):
        bus[f"stop{index}"] = stop
    return bus


def _bus_to_database(data, *, creating=False):
    values = {}
    for api_field, db_field in BUS_FIELDS.items():
        if api_field == "routeStops":
            continue
        if api_field in data:
            values[db_field] = data[api_field]

    stops = []
    for index in range(1, 51):
        stop = data.get(f"stop{index}")
        if stop:
            stops.append(str(stop))
    if stops:
        values["stops"] = stops
    if "routeStops" in data:
        route_stops = data["routeStops"]
        if not isinstance(route_stops, list) or not 2 <= len(route_stops) <= 52:
            raise ValueError("Route stop coordinates must include a source and destination.")
        normalized_route_stops = []
        for stop in route_stops:
            if not isinstance(stop, dict):
                raise ValueError("Each route stop must include a name and coordinates.")
            name = stop.get("name")
            coordinates = stop.get("coordinates")
            if (
                not isinstance(name, str)
                or not name.strip()
                or not isinstance(coordinates, list)
                or len(coordinates) != 2
            ):
                raise ValueError("Each route stop must include a name and longitude/latitude coordinates.")
            longitude, latitude = coordinates
            if (
                isinstance(longitude, bool)
                or isinstance(latitude, bool)
                or not isinstance(longitude, (int, float))
                or not isinstance(latitude, (int, float))
                or not math.isfinite(longitude)
                or not math.isfinite(latitude)
                or not -180 <= longitude <= 180
                or not -90 <= latitude <= 90
            ):
                raise ValueError("Route stop coordinates are outside valid longitude/latitude ranges.")
            normalized_route_stops.append({
                "name": name.strip(),
                "coordinates": [longitude, latitude],
            })
        values["route_stops"] = normalized_route_stops
    if creating:
        password = data.get("password")
        if not isinstance(password, str) or not password:
            raise ValueError("A driver password is required.")
        values["password_hash"] = generate_password_hash(password)
    return values


def _is_driver_authorized(bus_id):
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return False
    try:
        token = _driver_token_serializer.loads(auth_header[7:], max_age=8 * 60 * 60)
    except (BadSignature, SignatureExpired):
        return False
    return hmac.compare_digest(str(token.get("bus_id", "")), str(bus_id))


def _api_error(error):
    if isinstance(error, SupabaseNotConfigured):
        return jsonify({"error": "Supabase is not configured. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY."}), 503
    if isinstance(error, SupabaseConflict):
        return jsonify({"error": "The requested resource changed or is no longer available. Refresh and try again."}), 409
    if isinstance(error, requests.RequestException):
        app.logger.exception("Could not reach Supabase")
        return jsonify({"error": "Could not reach Supabase. Check the server configuration and network."}), 502
    if isinstance(error, SupabaseRequestError):
        return jsonify({
            "error": (
                "Supabase rejected the request. Check the Render logs for the provider response; "
                "if it reports missing columns, rerun supabase/schema.sql in Supabase."
            ),
        }), 502
    if isinstance(error, ValueError):
        return jsonify({"error": str(error)}), 400
    raise error


def _parse_iso_timestamp(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("A timestamp is required.")
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise ValueError("Use a valid ISO 8601 timestamp.") from error
    if parsed.tzinfo is None:
        raise ValueError("Timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _parse_uuid(value, field_name):
    if not isinstance(value, str):
        raise ValueError(f"A valid {field_name} is required.")
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError) as error:
        raise ValueError(f"A valid {field_name} is required.") from error


def _parse_provider_uuid(value, field_name):
    try:
        return _parse_uuid(value, field_name)
    except ValueError as error:
        app.logger.error("Supabase returned an invalid %s", field_name)
        raise SupabaseRequestError(f"Supabase returned an invalid {field_name}.") from error


def _require_supabase_rows(rows, resource_name, required_fields):
    if not isinstance(rows, list) or any(
        not isinstance(row, dict)
        or any(row.get(field) is None for field in required_fields)
        for row in rows
    ):
        app.logger.error("Supabase %s returned an invalid response", resource_name)
        raise SupabaseRequestError(f"Supabase returned an invalid {resource_name} response.")
    return rows


def _load_schedule_details(schedule_rows):
    schedule_rows = _require_supabase_rows(
        schedule_rows, "schedule list", ("id", "bus_id", "departure_at", "seat_capacity", "status")
    )
    if not schedule_rows:
        return []

    schedule_ids = []
    bus_ids = []
    for row in schedule_rows:
        schedule_ids.append(_parse_provider_uuid(row["id"], "schedule id"))
        bus_ids.append(_parse_provider_uuid(row["bus_id"], "bus id"))

    bus_rows = _supabase_table_request(
        "buses",
        "GET",
        params={
            "select": "id,bus_number,source,destination,stops,status,total_seats",
            "id": f"in.({','.join(sorted(set(bus_ids)))})",
        },
    )
    bus_rows = _require_supabase_rows(bus_rows, "schedule buses", ("id", "bus_number"))
    bus_by_id = {str(row["id"]): row for row in bus_rows}

    seat_rows = _supabase_table_request(
        "booking_seats",
        "GET",
        params={
            "select": "schedule_id,seat_number",
            "schedule_id": f"in.({','.join(sorted(set(schedule_ids)))})",
        },
    )
    seat_rows = _require_supabase_rows(
        seat_rows, "reserved seats", ("schedule_id", "seat_number")
    )
    seats_by_schedule = {}
    for row in seat_rows:
        schedule_id = str(row["schedule_id"])
        seat_number = row["seat_number"]
        if not isinstance(seat_number, int) or isinstance(seat_number, bool):
            app.logger.error("Supabase returned a non-integer reserved seat number")
            raise SupabaseRequestError("Supabase returned an invalid reserved seat.")
        seats_by_schedule.setdefault(schedule_id, set()).add(seat_number)

    details = []
    for row in schedule_rows:
        schedule_id = str(row["id"])
        bus = bus_by_id.get(str(row["bus_id"]))
        if bus is None:
            app.logger.error("Supabase schedule references a missing bus")
            raise SupabaseRequestError("Supabase returned a schedule without its bus.")
        capacity = row["seat_capacity"]
        if not isinstance(capacity, int) or isinstance(capacity, bool) or capacity < 1:
            app.logger.error("Supabase returned an invalid schedule seat capacity")
            raise SupabaseRequestError("Supabase returned an invalid seat capacity.")
        try:
            _parse_iso_timestamp(row["departure_at"])
        except ValueError as error:
            app.logger.error("Supabase returned an invalid schedule departure")
            raise SupabaseRequestError("Supabase returned an invalid schedule departure.") from error
        booked_seats = sorted(seats_by_schedule.get(schedule_id, set()))
        details.append({
            "id": schedule_id,
            "busId": str(row["bus_id"]),
            "busNumber": bus.get("bus_number"),
            "source": bus.get("source"),
            "destination": bus.get("destination"),
            "stops": bus.get("stops") if isinstance(bus.get("stops"), list) else [],
            "busStatus": bus.get("status"),
            "departureAt": row["departure_at"],
            "seatCapacity": capacity,
            "status": row["status"],
            "bookedSeatNumbers": booked_seats,
            "availableSeatNumbers": [
                seat for seat in range(1, capacity + 1) if seat not in seats_by_schedule.get(schedule_id, set())
            ],
            "bookedSeatCount": len(booked_seats),
        })
    return details


def _route_has_endpoints(schedule, origin, destination):
    route = [
        schedule.get("source"),
        *(schedule.get("stops") or []),
        schedule.get("destination"),
    ]
    normalized_route = [
        place.strip().casefold()
        for place in route
        if isinstance(place, str) and place.strip()
    ]
    normalized_origin = origin.strip().casefold()
    normalized_destination = destination.strip().casefold()
    try:
        origin_index = normalized_route.index(normalized_origin)
        destination_index = normalized_route.index(normalized_destination)
    except ValueError:
        return False
    return origin_index < destination_index


def admin_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("index"))
        return view(*args, **kwargs)
    return wrapped_view


def _start_admin_session(user_data, fallback_email):
    session.clear()
    session['is_admin'] = True
    session['admin_email'] = user_data.get('email', fallback_email)
    session.permanent = True


# --- Translations for the ULTRA-CONCISE SMS message ---
SMS_TRANSLATIONS = {
    'en-IN': "Bus {bus_number} | Route: {route} | Seats: {seats} | Wx: {weather} | {link}",
    'hi-IN': "बस {bus_number} | मार्ग: {route} | सीटें: {seats} | मौसम: {weather} | {link}",
    'te-IN': "బస్సు {bus_number} | మార్గం: {route} | సీట్లు: {seats} | వాతా: {weather} | {link}",
    'ta-IN': "பஸ் {bus_number} | வழி: {route} | இடங்கள்: {seats} | வானிலை: {weather} | {link}"
}

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_PHONE_NUMBER = os.getenv("TWILIO_PHONE_NUMBER", "")

twilio_client = None

if TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_PHONE_NUMBER:
    try:
        from twilio.rest import Client
        twilio_client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
        print("Twilio client initialized successfully.")
    except Exception as e:
        print(f"Error initializing Twilio client: {e}")
        twilio_client = None
else:
    print("Twilio credentials not provided. SMS functionality will be disabled.")

# --- HTML Page Routes ---
@app.route('/')
def index(): return render_template('index.html')
@app.route('/user')
def user():
    return render_template(
        'user.html',
        authenticated=bool(session.get('passenger_id')),
        passenger_email=session.get('passenger_email', ''),
    )


@app.route('/api/places/search')
def place_search_api():
    query = request.args.get('q', '').strip()
    if len(query) < 3 or len(query) > 120:
        return jsonify({'error': 'Enter a place name between 3 and 120 characters.'}), 400
    try:
        return jsonify({'features': _search_places(query)})
    except requests.RequestException:
        app.logger.exception("Could not reach OpenStreetMap place search")
        return jsonify({'error': 'Place search is temporarily unavailable. Please try again.'}), 502
    except (TypeError, ValueError):
        app.logger.exception("OpenStreetMap place search returned an invalid response")
        return jsonify({'error': 'The place search service returned an invalid response.'}), 502


@app.route('/api/places/reverse')
def place_reverse_api():
    try:
        latitude = float(request.args['lat'])
        longitude = float(request.args['lon'])
    except (KeyError, TypeError, ValueError):
        return jsonify({'error': 'Valid latitude and longitude are required.'}), 400
    if not math.isfinite(latitude) or not math.isfinite(longitude):
        return jsonify({'error': 'Coordinates must be finite numbers.'}), 400
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return jsonify({'error': 'Coordinates are outside the valid map range.'}), 400

    try:
        return jsonify({'name': _reverse_place_name(latitude, longitude)})
    except requests.RequestException:
        app.logger.exception("Could not reach OpenStreetMap reverse place search")
        return jsonify({'error': 'Location name lookup is temporarily unavailable.'}), 502
    except (TypeError, ValueError):
        app.logger.exception("OpenStreetMap reverse place search returned an invalid response")
        return jsonify({'error': 'The location search service returned an invalid response.'}), 502


@app.route('/api/routes/driving')
def driving_route_api():
    coordinates_query = request.args.get('coordinates')
    try:
        if coordinates_query:
            coordinate_pairs = []
            for pair in coordinates_query.split(';'):
                values = pair.split(',')
                if len(values) != 2:
                    raise ValueError
                coordinate_pairs.append((float(values[0]), float(values[1])))
            if len(coordinate_pairs) < 2 or len(coordinate_pairs) > 52:
                raise ValueError
        else:
            coordinate_pairs = [
                (float(request.args['startLon']), float(request.args['startLat'])),
                (float(request.args['endLon']), float(request.args['endLat'])),
            ]
    except (KeyError, TypeError, ValueError):
        return jsonify({'error': 'Provide 2 to 52 valid route coordinates.'}), 400

    if not all(math.isfinite(value) for pair in coordinate_pairs for value in pair):
        return jsonify({'error': 'Coordinates must be finite numbers.'}), 400
    if not all(-180 <= lon <= 180 and -90 <= lat <= 90 for lon, lat in coordinate_pairs):
        return jsonify({'error': 'Coordinates are outside the valid map range.'}), 400

    try:
        route_coordinates = ';'.join(f'{lon},{lat}' for lon, lat in coordinate_pairs)
        response = requests.get(
            f"https://router.project-osrm.org/route/v1/driving/"
            f"{route_coordinates}",
            params={'overview': 'full', 'geometries': 'geojson', 'steps': 'false'},
            timeout=30,
        )
        response.raise_for_status()
        result = response.json()
    except requests.RequestException:
        app.logger.exception("Could not reach the driving route service")
        return jsonify({'error': 'Route calculation is temporarily unavailable. Please try again.'}), 502
    except ValueError:
        app.logger.exception("Driving route service returned invalid JSON")
        return jsonify({'error': 'The route service returned an invalid response.'}), 502

    routes = result.get('routes') if isinstance(result, dict) else None
    if isinstance(result, dict) and result.get('code') == 'NoRoute':
        return jsonify({'error': 'No driving route was found between those locations.'}), 404
    if not isinstance(routes, list):
        app.logger.error("Driving route service returned an invalid routes list")
        return jsonify({'error': 'The route service returned an invalid response.'}), 502
    if not routes:
        return jsonify({'error': 'No driving route was found between those locations.'}), 404
    route = routes[0]
    geometry = route.get('geometry') if isinstance(route, dict) else None
    distance = route.get('distance') if isinstance(route, dict) else None
    duration = route.get('duration') if isinstance(route, dict) else None
    if (
        not isinstance(geometry, dict)
        or geometry.get('type') != 'LineString'
        or not isinstance(geometry.get('coordinates'), list)
        or len(geometry['coordinates']) < 2
        or any(
            not isinstance(point, list)
            or len(point) < 2
            or not all(isinstance(value, (int, float)) and math.isfinite(value) for value in point[:2])
            or not (-180 <= point[0] <= 180 and -90 <= point[1] <= 90)
            for point in geometry['coordinates']
        )
    ):
        app.logger.error("Driving route service returned invalid route geometry")
        return jsonify({'error': 'The route service returned an invalid response.'}), 502
    try:
        distance = float(distance)
        duration = float(duration)
    except (TypeError, ValueError):
        app.logger.error("Driving route service returned invalid route metrics")
        return jsonify({'error': 'The route service returned an invalid response.'}), 502
    if not math.isfinite(distance) or distance < 0 or not math.isfinite(duration) or duration < 0:
        app.logger.error("Driving route service returned invalid route metrics")
        return jsonify({'error': 'The route service returned an invalid response.'}), 502
    return jsonify({
        'type': 'FeatureCollection',
        'features': [{
            'type': 'Feature',
            'geometry': geometry,
            'properties': {'summary': {'distance': distance, 'duration': duration}},
        }],
    })


@app.route('/admin_dashboard')
@app.route('/bus')
@admin_required
def bus(): return render_template('bus.html')
@app.route('/add_bus')
@admin_required
def add_bus(): return render_template('add_bus.html')

@app.route('/admin_schedules')
@admin_required
def admin_schedules(): return render_template('admin_schedules.html')


@app.route('/api/passenger/register', methods=['POST'])
def passenger_register_api():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'A JSON registration request is required.'}), 400

    email = data.get('email')
    password = data.get('password')
    password_confirmation = data.get('passwordConfirmation')
    if not isinstance(email, str) or not isinstance(password, str):
        return jsonify({'error': 'Email and password are required.'}), 400

    email = email.strip().lower()
    if not email or len(email) > 254 or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
        return jsonify({'error': 'Enter a valid email address.'}), 400
    if len(password) < 8 or len(password) > 128:
        return jsonify({'error': 'Password must be between 8 and 128 characters.'}), 400
    if password_confirmation != password:
        return jsonify({'error': 'Passwords do not match.'}), 400

    try:
        response = _supabase_auth_request('signup', {'email': email, 'password': password})
    except SupabaseAuthNotConfigured:
        return jsonify({'error': 'Passenger sign-in is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY.'}), 503
    except requests.RequestException:
        app.logger.exception("Could not reach Supabase Auth")
        return jsonify({'error': 'Could not reach the sign-in service. Please try again.'}), 502

    if response.status_code not in {200, 201}:
        if response.status_code in {400, 422}:
            return jsonify({'error': 'Could not create the account. Check the email and password, or sign in if you already registered.'}), 400
        if response.status_code == 429:
            return jsonify({'error': 'Too many sign-up attempts. Please wait and try again.'}), 429
        app.logger.error("Supabase Auth sign-up returned HTTP %s", response.status_code)
        return jsonify({'error': 'The sign-in service could not create the account.'}), 502

    try:
        result = response.json()
    except ValueError:
        app.logger.error("Supabase Auth returned invalid sign-up JSON")
        return jsonify({'error': 'The sign-in service returned an invalid response.'}), 502

    if not isinstance(result, dict):
        app.logger.error("Supabase Auth returned invalid sign-up JSON")
        return jsonify({'error': 'The sign-in service returned an invalid response.'}), 502
    user_data = result.get('user') or result
    access_token = result.get('access_token')
    if access_token and isinstance(user_data, dict) and user_data.get('id'):
        session.clear()
        session['passenger_id'] = str(user_data['id'])
        session['passenger_email'] = user_data.get('email', email)
        session.permanent = True
        return jsonify({'success': True, 'authenticated': True})

    return jsonify({
        'success': True,
        'authenticated': False,
        'message': 'No new session was created. If this email is already registered, sign in instead.',
    })


@app.route('/api/passenger/login', methods=['POST'])
def passenger_login_api():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'A JSON sign-in request is required.'}), 400

    email = data.get('email')
    password = data.get('password')
    if not isinstance(email, str) or not isinstance(password, str) or not email.strip() or not password:
        return jsonify({'error': 'Email and password are required.'}), 400

    try:
        response = _supabase_auth_request(
            'token?grant_type=password',
            {'email': email.strip().lower(), 'password': password},
        )
    except SupabaseAuthNotConfigured:
        return jsonify({'error': 'Passenger sign-in is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY.'}), 503
    except requests.RequestException:
        app.logger.exception("Could not reach Supabase Auth")
        return jsonify({'error': 'Could not reach the sign-in service. Please try again.'}), 502

    if response.status_code != 200:
        if response.status_code == 429:
            return jsonify({'error': 'Too many sign-in attempts. Please wait and try again.'}), 429
        if response.status_code in {400, 401, 422}:
            return jsonify({'error': 'Email or password is incorrect.'}), 401
        app.logger.error("Supabase Auth sign-in returned HTTP %s", response.status_code)
        return jsonify({'error': 'The sign-in service could not sign you in.'}), 502

    try:
        result = response.json()
    except ValueError:
        app.logger.error("Supabase Auth returned invalid sign-in JSON")
        return jsonify({'error': 'The sign-in service returned an invalid response.'}), 502

    if not isinstance(result, dict):
        app.logger.error("Supabase Auth returned invalid sign-in JSON")
        return jsonify({'error': 'The sign-in service returned an invalid response.'}), 502
    user_data = result.get('user') or {}
    if not isinstance(user_data, dict) or not result.get('access_token') or not user_data.get('id'):
        return jsonify({'error': 'Could not establish a passenger session. Confirm your email and try again.'}), 401

    session.clear()
    session['passenger_id'] = str(user_data['id'])
    session['passenger_email'] = user_data.get('email', email.strip().lower())
    session.permanent = True
    return jsonify({'success': True, 'authenticated': True})


@app.route('/api/passenger/logout', methods=['POST'])
def passenger_logout_api():
    session.pop('passenger_id', None)
    session.pop('passenger_email', None)
    return jsonify({'success': True})


@app.route('/api/passenger/services')
def passenger_services_api():
    if not session.get('passenger_id'):
        return jsonify({'error': 'Passenger sign-in is required.'}), 401
    try:
        rows = _supabase_request(
            'GET',
            params={
                'select': (
                    'id,bus_number,number_plate,source,destination,stops,status,'
                    'current_lat,current_lon,available_seats,total_seats,updated_at'
                ),
                'order': 'bus_number.asc',
                'limit': '250',
            },
        )
        if not isinstance(rows, list) or any(
            not isinstance(row, dict) or row.get('id') is None
            for row in rows
        ):
            app.logger.error("Supabase passenger service list returned an invalid response")
            return jsonify({'error': 'The bus service returned an invalid response.'}), 502
        return jsonify([
            {
                'objectId': str(row['id']),
                'busNumber': row.get('bus_number'),
                'numberPlate': row.get('number_plate'),
                'source': row.get('source'),
                'destination': row.get('destination'),
                'stops': [
                    stop for stop in row.get('stops', [])
                    if isinstance(stop, str)
                ] if isinstance(row.get('stops'), list) else [],
                'status': row.get('status'),
                'currentLat': row.get('current_lat'),
                'currentLon': row.get('current_lon'),
                'availableSeats': row.get('available_seats'),
                'totalSeats': row.get('total_seats'),
                'updated': row.get('updated_at'),
            }
            for row in rows
        ])
    except (SupabaseNotConfigured, SupabaseRequestError, requests.RequestException) as error:
        return _api_error(error)


@app.route('/api/passenger/schedules')
def passenger_schedules_api():
    if not session.get('passenger_id'):
        return jsonify({'error': 'Passenger sign-in is required.'}), 401

    origin = request.args.get('origin', '').strip()
    destination = request.args.get('destination', '').strip()
    if not origin or not destination or len(origin) > 100 or len(destination) > 100:
        return jsonify({'error': 'Enter valid origin and destination names.'}), 400
    try:
        departure_start = _parse_iso_timestamp(request.args.get('departureStart'))
        departure_end = _parse_iso_timestamp(request.args.get('departureEnd'))
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    if departure_end <= departure_start or departure_end - departure_start > timedelta(days=2):
        return jsonify({'error': 'Choose a departure search window of up to two days.'}), 400

    try:
        rows = _supabase_table_request(
            'bus_schedules',
            'GET',
            params=[
                ('select', 'id,bus_id,departure_at,seat_capacity,status'),
                ('departure_at', f'gte.{departure_start.isoformat()}'),
                ('departure_at', f'lt.{departure_end.isoformat()}'),
                ('order', 'departure_at.asc'),
                ('limit', '250'),
            ],
        )
        schedules = _load_schedule_details(rows)
        now = datetime.now(timezone.utc)
        return jsonify([
            schedule for schedule in schedules
            if schedule['status'] == 'scheduled'
            and schedule['busStatus'] == 'active'
            and _parse_iso_timestamp(schedule['departureAt']) > now
            and departure_start <= _parse_iso_timestamp(schedule['departureAt']) < departure_end
            and _route_has_endpoints(schedule, origin, destination)
        ])
    except (SupabaseNotConfigured, SupabaseRequestError, SupabaseConflict, requests.RequestException) as error:
        return _api_error(error)


@app.route('/api/passenger/bookings', methods=['GET', 'POST'])
def passenger_bookings_api():
    passenger_id = session.get('passenger_id')
    if not passenger_id:
        return jsonify({'error': 'Passenger sign-in is required.'}), 401

    if request.method == 'GET':
        try:
            booking_rows = _supabase_table_request(
                'passenger_bookings',
                'GET',
                params={
                    'select': (
                        'id,booking_reference,schedule_id,passenger_name,passenger_phone,status,created_at'
                    ),
                    'passenger_id': f'eq.{passenger_id}',
                    'order': 'created_at.desc',
                    'limit': '50',
                },
            )
            booking_rows = _require_supabase_rows(
                booking_rows,
                'passenger booking list',
                ('id', 'booking_reference', 'schedule_id', 'status', 'created_at'),
            )
            if not booking_rows:
                return jsonify([])

            booking_ids = [_parse_provider_uuid(row['id'], 'booking id') for row in booking_rows]
            schedule_ids = [_parse_provider_uuid(row['schedule_id'], 'schedule id') for row in booking_rows]
            seat_rows = _supabase_table_request(
                'booking_seats',
                'GET',
                params={
                    'select': 'booking_id,seat_number',
                    'booking_id': f"in.({','.join(sorted(set(booking_ids)))})",
                },
            )
            seat_rows = _require_supabase_rows(
                seat_rows, 'passenger booking seats', ('booking_id', 'seat_number')
            )
            seats_by_booking = {}
            for row in seat_rows:
                if not isinstance(row['seat_number'], int) or isinstance(row['seat_number'], bool):
                    app.logger.error("Supabase returned a non-integer booking seat number")
                    raise SupabaseRequestError("Supabase returned an invalid booking seat.")
                seats_by_booking.setdefault(str(row['booking_id']), []).append(row['seat_number'])

            schedule_rows = _supabase_table_request(
                'bus_schedules',
                'GET',
                params={
                    'select': 'id,bus_id,departure_at,seat_capacity,status',
                    'id': f"in.({','.join(sorted(set(schedule_ids)))})",
                },
            )
            schedule_details = _load_schedule_details(schedule_rows)
            details_by_id = {schedule['id']: schedule for schedule in schedule_details}
            bookings = []
            for row in booking_rows:
                schedule = details_by_id.get(str(row['schedule_id']))
                if schedule is None:
                    app.logger.error("Supabase booking references a missing schedule")
                    raise SupabaseRequestError("Supabase returned a booking without its schedule.")
                try:
                    _parse_iso_timestamp(row['created_at'])
                except ValueError as error:
                    app.logger.error("Supabase returned an invalid booking timestamp")
                    raise SupabaseRequestError("Supabase returned an invalid booking timestamp.") from error
                bookings.append({
                    'id': str(row['id']),
                    'bookingReference': row['booking_reference'],
                    'passengerName': row.get('passenger_name'),
                    'passengerPhone': row.get('passenger_phone'),
                    'status': row['status'],
                    'createdAt': row['created_at'],
                    'busNumber': schedule['busNumber'],
                    'source': schedule['source'],
                    'destination': schedule['destination'],
                    'departureAt': schedule['departureAt'],
                    'seatNumbers': sorted(seats_by_booking.get(str(row['id']), [])),
                })
            return jsonify(bookings)
        except (SupabaseNotConfigured, SupabaseRequestError, SupabaseConflict, requests.RequestException, ValueError) as error:
            return _api_error(error)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'A JSON reservation request is required.'}), 400
    try:
        schedule_id = _parse_uuid(data.get('scheduleId'), 'schedule id')
    except ValueError as error:
        return jsonify({'error': str(error)}), 400

    passenger_name = data.get('passengerName')
    passenger_phone = data.get('passengerPhone')
    if not isinstance(passenger_name, str) or not passenger_name.strip() or len(passenger_name.strip()) > 100:
        return jsonify({'error': 'Enter a passenger name of up to 100 characters.'}), 400
    if not isinstance(passenger_phone, str):
        return jsonify({'error': 'Enter a valid passenger phone number.'}), 400
    phone = passenger_phone.strip()
    phone_digits = re.sub(r'\D', '', phone)
    if not re.fullmatch(r'\+?[0-9 ()-]{7,24}', phone) or not 8 <= len(phone_digits) <= 15:
        return jsonify({'error': 'Enter a valid passenger phone number.'}), 400
    seat_numbers = data.get('seatNumbers')
    if (
        not isinstance(seat_numbers, list)
        or not seat_numbers
        or len(seat_numbers) > 6
        or any(not isinstance(seat, int) or isinstance(seat, bool) for seat in seat_numbers)
        or len(set(seat_numbers)) != len(seat_numbers)
    ):
        return jsonify({'error': 'Choose between one and six unique seat numbers.'}), 400
    passenger_email = session.get('passenger_email')
    if not isinstance(passenger_email, str) or not passenger_email.strip():
        return jsonify({'error': 'Your sign-in email is unavailable. Sign in again before booking.'}), 401

    try:
        schedule_rows = _supabase_table_request(
            'bus_schedules',
            'GET',
            params={
                'select': 'id,bus_id,departure_at,seat_capacity,status',
                'id': f'eq.{schedule_id}',
                'limit': '1',
            },
        )
        schedules = _load_schedule_details(schedule_rows)
        if not schedules:
            return jsonify({'error': 'Departure not found.'}), 404
        schedule = schedules[0]
        if (
            schedule['status'] != 'scheduled'
            or schedule['busStatus'] != 'active'
            or _parse_iso_timestamp(schedule['departureAt']) <= datetime.now(timezone.utc)
        ):
            return jsonify({'error': 'This departure is no longer available.'}), 409
        if any(
            seat < 1 or seat > schedule['seatCapacity']
            or seat not in schedule['availableSeatNumbers']
            for seat in seat_numbers
        ):
            return jsonify({'error': 'One or more selected seats are no longer available. Refresh and choose again.'}), 409

        result = _supabase_rpc_request(
            'reserve_bus_seats',
            {
                'p_passenger_id': str(passenger_id),
                'p_passenger_email': passenger_email.strip().lower(),
                'p_schedule_id': schedule_id,
                'p_passenger_name': passenger_name.strip(),
                'p_passenger_phone': phone,
                'p_seat_numbers': seat_numbers,
            },
        )
        if not isinstance(result, dict) or not result.get('bookingReference'):
            app.logger.error("Supabase reservation RPC returned an invalid response")
            raise SupabaseRequestError("Supabase returned an invalid reservation response.")
        return jsonify(result), 201
    except SupabaseConflict:
        return jsonify({'error': 'One or more selected seats were just reserved. Refresh and choose again.'}), 409
    except (SupabaseNotConfigured, SupabaseRequestError, requests.RequestException, ValueError) as error:
        return _api_error(error)


@app.route('/api/admin/schedules', methods=['GET', 'POST'])
def admin_schedules_api():
    if not session.get('is_admin'):
        return jsonify({'error': 'Administrator sign-in is required.'}), 401

    if request.method == 'GET':
        try:
            rows = _supabase_table_request(
                'bus_schedules',
                'GET',
                params={
                    'select': 'id,bus_id,departure_at,seat_capacity,status',
                    'order': 'departure_at.asc',
                    'limit': '250',
                },
            )
            return jsonify(_load_schedule_details(rows))
        except (SupabaseNotConfigured, SupabaseRequestError, SupabaseConflict, requests.RequestException, ValueError) as error:
            return _api_error(error)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'A JSON departure schedule is required.'}), 400
    try:
        bus_id = _parse_uuid(data.get('busId'), 'bus id')
        departure_at = _parse_iso_timestamp(data.get('departureAt'))
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    capacity = data.get('seatCapacity')
    if not isinstance(capacity, int) or isinstance(capacity, bool) or not 1 <= capacity <= 250:
        return jsonify({'error': 'Seat capacity must be between 1 and 250.'}), 400
    if departure_at <= datetime.now(timezone.utc):
        return jsonify({'error': 'The departure must be in the future.'}), 400

    try:
        bus_rows = _supabase_table_request(
            'buses',
            'GET',
            params={
                'select': 'id,bus_number,status,total_seats',
                'id': f'eq.{bus_id}',
                'limit': '1',
            },
        )
        bus_rows = _require_supabase_rows(bus_rows, 'schedule bus', ('id', 'bus_number', 'status'))
        if not bus_rows:
            return jsonify({'error': 'Bus not found.'}), 404
        bus = bus_rows[0]
        if bus['status'] != 'active':
            return jsonify({'error': 'Only active buses can be scheduled.'}), 409
        total_seats = bus.get('total_seats')
        if isinstance(total_seats, int) and not isinstance(total_seats, bool) and capacity > total_seats:
            return jsonify({'error': 'Schedule seat capacity cannot exceed the bus seat count.'}), 400

        rows = _supabase_table_request(
            'bus_schedules',
            'POST',
            payload={
                'bus_id': bus_id,
                'departure_at': departure_at.isoformat(),
                'seat_capacity': capacity,
            },
        )
        schedules = _load_schedule_details(rows)
        if not schedules:
            app.logger.error("Supabase schedule creation returned no schedule")
            raise SupabaseRequestError("Supabase did not return the created schedule.")
        return jsonify(schedules[0]), 201
    except SupabaseConflict:
        return jsonify({'error': 'A departure for this bus already exists at that time.'}), 409
    except (SupabaseNotConfigured, SupabaseRequestError, requests.RequestException, ValueError) as error:
        return _api_error(error)


@app.route('/api/admin/register', methods=['POST'])
def admin_register_api():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'A JSON registration request is required.'}), 400

    email = data.get('email')
    password = data.get('password')
    password_confirmation = data.get('passwordConfirmation')
    if not isinstance(email, str) or not isinstance(password, str):
        return jsonify({'error': 'Email and password are required.'}), 400

    email = email.strip().lower()
    if email not in ADMIN_EMAILS:
        return jsonify({'error': 'This email address is not approved for administrator registration.'}), 403
    if len(password) < 8 or len(password) > 128:
        return jsonify({'error': 'Password must be between 8 and 128 characters.'}), 400
    if password_confirmation != password:
        return jsonify({'error': 'Passwords do not match.'}), 400

    try:
        response = _supabase_auth_request('signup', {'email': email, 'password': password})
    except SupabaseAuthNotConfigured:
        return jsonify({'error': 'Admin sign-in is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY.'}), 503
    except requests.RequestException:
        app.logger.exception("Could not reach Supabase Auth")
        return jsonify({'error': 'Could not reach the sign-in service. Please try again.'}), 502

    if response.status_code not in {200, 201}:
        if response.status_code in {400, 422}:
            return jsonify({'error': 'Could not create the account. Check the email and password, or sign in if you already registered.'}), 400
        if response.status_code == 429:
            return jsonify({'error': 'Too many sign-up attempts. Please wait and try again.'}), 429
        app.logger.error("Supabase Auth admin sign-up returned HTTP %s", response.status_code)
        return jsonify({'error': 'The sign-in service could not create the account.'}), 502

    try:
        result = response.json()
    except ValueError:
        app.logger.error("Supabase Auth returned invalid admin sign-up JSON")
        return jsonify({'error': 'The sign-in service returned an invalid response.'}), 502

    if not isinstance(result, dict):
        app.logger.error("Supabase Auth returned invalid admin sign-up JSON")
        return jsonify({'error': 'The sign-in service returned an invalid response.'}), 502
    user_data = result.get('user') or result
    if result.get('access_token') and isinstance(user_data, dict) and user_data.get('id'):
        _start_admin_session(user_data, email)
        return jsonify({'success': True, 'authenticated': True})

    return jsonify({
        'success': True,
        'authenticated': False,
        'message': 'No new session was created. If this email is already registered, sign in instead.',
    })


@app.route('/admin_login', methods=['POST'])
def admin_login():
    data = request.get_json(silent=True) or request.form
    email = str(data.get('email', '')).strip().lower()
    password = data.get('password', '')
    if not isinstance(password, str) or not email:
        return jsonify({'success': False, 'error': 'Email and password are required.'}), 400
    if email not in ADMIN_EMAILS:
        return jsonify({'success': False, 'error': 'This email address is not approved for administrator access.'}), 403

    try:
        response = _supabase_auth_request(
            'token?grant_type=password',
            {'email': email, 'password': password},
        )
    except SupabaseAuthNotConfigured:
        return jsonify({'success': False, 'error': 'Admin sign-in is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY.'}), 503
    except requests.RequestException:
        app.logger.exception("Could not reach Supabase Auth")
        return jsonify({'success': False, 'error': 'Could not reach the sign-in service. Please try again.'}), 502

    if response.status_code != 200:
        if response.status_code == 429:
            return jsonify({'success': False, 'error': 'Too many sign-in attempts. Please wait and try again.'}), 429
        if response.status_code in {400, 401, 422}:
            return jsonify({'success': False, 'error': 'Email or password is incorrect.'}), 401
        app.logger.error("Supabase Auth admin sign-in returned HTTP %s", response.status_code)
        return jsonify({'success': False, 'error': 'The sign-in service could not sign you in.'}), 502

    try:
        result = response.json()
    except ValueError:
        app.logger.error("Supabase Auth returned invalid admin sign-in JSON")
        return jsonify({'success': False, 'error': 'The sign-in service returned an invalid response.'}), 502

    if not isinstance(result, dict):
        app.logger.error("Supabase Auth returned invalid admin sign-in JSON")
        return jsonify({'success': False, 'error': 'The sign-in service returned an invalid response.'}), 502
    user_data = result.get('user') or {}
    if not isinstance(user_data, dict) or not result.get('access_token') or not user_data.get('id'):
        return jsonify({'success': False, 'error': 'Could not establish an administrator session. Confirm your email and try again.'}), 401
    authenticated_email = user_data.get('email')
    if not isinstance(authenticated_email, str) or authenticated_email.strip().lower() not in ADMIN_EMAILS:
        return jsonify({'success': False, 'error': 'This email address is not approved for administrator access.'}), 403

    _start_admin_session(user_data, email)
    return jsonify({'success': True})


@app.route('/admin_logout', methods=['POST'])
def admin_logout():
    session.clear()
    return jsonify({'success': True})


@app.route('/api/buses', methods=['GET', 'POST'])
def buses_api():
    if request.method == 'GET':
        if not session.get('is_admin'):
            return jsonify({'error': 'Administrator sign-in is required.'}), 401
        try:
            rows = _supabase_request('GET', params={'select': '*', 'order': 'created_at.desc'})
            return jsonify([_bus_from_database(row) for row in rows])
        except (SupabaseNotConfigured, SupabaseRequestError, requests.RequestException) as error:
            return _api_error(error)

    if not session.get('is_admin'):
        return jsonify({'error': 'Administrator sign-in is required.'}), 401
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'A JSON bus record is required.'}), 400
    try:
        values = _bus_to_database(data, creating=True)
        if not values.get('bus_number'):
            return jsonify({'error': 'A bus number is required.'}), 400
        rows = _supabase_request('POST', payload=values)
        return jsonify(_bus_from_database(rows[0])), 201
    except (SupabaseNotConfigured, SupabaseRequestError, requests.RequestException, ValueError) as error:
        return _api_error(error)


@app.route('/api/buses/search')
def search_buses_api():
    bus_number = request.args.get('busNumber', '').strip()
    if not bus_number:
        return jsonify({'error': 'A bus number is required.'}), 400
    try:
        rows = _supabase_request(
            'GET',
            params={'select': '*', 'bus_number': f'eq.{bus_number}', 'limit': '1'},
        )
        return jsonify([_bus_from_database(row) for row in rows])
    except (SupabaseNotConfigured, SupabaseRequestError, requests.RequestException) as error:
        return _api_error(error)


@app.route('/api/buses/<bus_id>', methods=['GET', 'PATCH'])
def bus_api(bus_id):
    if request.method == 'GET':
        try:
            rows = _supabase_request('GET', params={'select': '*', 'id': f'eq.{bus_id}', 'limit': '1'})
            if not rows:
                return jsonify({'error': 'Bus not found.'}), 404
            return jsonify(_bus_from_database(rows[0]))
        except (SupabaseNotConfigured, SupabaseRequestError, requests.RequestException) as error:
            return _api_error(error)

    is_admin = bool(session.get('is_admin'))
    is_driver = not is_admin and _is_driver_authorized(bus_id)
    if not is_admin and not is_driver:
        return jsonify({'error': 'Sign in as an administrator or this bus driver to update the bus.'}), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'A JSON update is required.'}), 400
    if is_driver:
        data = {key: value for key, value in data.items() if key in DRIVER_EDITABLE_FIELDS}
    try:
        values = _bus_to_database(data)
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    if not values:
        return jsonify({'error': 'No editable bus fields were provided.'}), 400
    try:
        rows = _supabase_request(
            'PATCH',
            params={'id': f'eq.{bus_id}', 'select': '*'},
            payload=values,
        )
        if not rows:
            return jsonify({'error': 'Bus not found.'}), 404
        return jsonify(_bus_from_database(rows[0]))
    except (SupabaseNotConfigured, SupabaseRequestError, requests.RequestException) as error:
        return _api_error(error)


@app.route('/api/driver_login', methods=['POST'])
def driver_login_api():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'A JSON sign-in request is required.'}), 400
    bus_number = str(data.get('busNumber', '')).strip()
    password = data.get('password')
    if not bus_number or not isinstance(password, str) or not password:
        return jsonify({'error': 'Bus number and driver password are required.'}), 400

    try:
        rows = _supabase_request(
            'GET',
            params={'select': '*', 'bus_number': f'eq.{bus_number}', 'limit': '1'},
        )
        if not rows or not check_password_hash(rows[0].get('password_hash', ''), password):
            return jsonify({'error': 'Bus number or password is incorrect.'}), 401
        row = rows[0]
        if row.get('status') != 'active':
            return jsonify({'error': 'This bus is not active. Contact an administrator.'}), 403
        token = _driver_token_serializer.dumps({'bus_id': str(row['id'])})
        return jsonify({'bus': _bus_from_database(row), 'driverToken': token})
    except (SupabaseNotConfigured, SupabaseRequestError, requests.RequestException) as error:
        return _api_error(error)


@app.route('/driver_dashboard')
def driver_dashboard():
    # Avoid serving a cached dashboard that still uses the retired data provider.
    response = make_response(render_template('driver_dashboard.html'))
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    return response


# --- API Endpoints ---
@app.route('/detect_crowd', methods=['POST'])
def detect_crowd():
    """Compatibility endpoint for cached dashboards; detects full-body people with OpenCV HOG."""
    global _person_detector

    data = request.get_json(silent=True)
    image_data = data.get('image') if isinstance(data, dict) else None
    if not isinstance(image_data, str) or ',' not in image_data:
        return jsonify({'error': 'A base64 camera image is required.'}), 400

    try:
        encoded_image = image_data.split(',', 1)[1]
        image_bytes = base64.b64decode(encoded_image, validate=True)
        import cv2
        import numpy as np

        image_array = np.frombuffer(image_bytes, dtype=np.uint8)
        frame = cv2.imdecode(image_array, cv2.IMREAD_COLOR)
        if frame is None:
            return jsonify({'error': 'The camera image could not be decoded.'}), 400

        # Limit processing cost for large webcam frames.
        height, width = frame.shape[:2]
        scale = min(1.0, 640 / max(height, width))
        if scale < 1.0:
            frame = cv2.resize(frame, (int(width * scale), int(height * scale)))

        if _person_detector is None:
            _person_detector = cv2.HOGDescriptor()
            _person_detector.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

        boxes, weights = _person_detector.detectMultiScale(
            frame, winStride=(8, 8), padding=(8, 8), scale=1.05
        )
        if len(boxes) == 0:
            count = 0
        else:
            scores = [float(score) for score in weights]
            kept = cv2.dnn.NMSBoxes(boxes.tolist(), scores, score_threshold=0.0, nms_threshold=0.4)
            count = len(kept)
        return jsonify({'crowd_count': count, 'detector': 'opencv-hog'})
    except (ValueError, binascii.Error):
        return jsonify({'error': 'The camera image is not valid base64 data.'}), 400
    except ImportError:
        return jsonify({'error': 'OpenCV is not installed. Run: pip install -r requirements.txt'}), 503
    except Exception as e:
        app.logger.exception('Legacy camera person detection failed')
        return jsonify({'error': f'Person detection failed: {e}'}), 500

@app.route('/send_sms', methods=['POST'])
def send_sms():
    if not twilio_client:
        return jsonify({'success': False, 'error': 'Twilio service is not configured on the server.'}), 500

    data = request.get_json()
    if not isinstance(data, dict):
        return jsonify({'success': False, 'error': 'A JSON request body is required.'}), 400
    phone_number = data.get('phone_number')
    bus_details = data.get('bus_details')
    language = data.get('language', 'en-IN') # Get language, default to English

    if not phone_number or not isinstance(bus_details, dict):
        return jsonify({'success': False, 'error': 'Missing phone number or bus details.'}), 400

    try:
        # Sanitize weather data to remove Unicode characters
        weather_str = str(bus_details.get('weather', 'N/A'))
        match = re.search(r'[\d.]+', weather_str)
        sanitized_weather = match.group(0) + 'c' if match else 'N/A'

        # --- CORRECTED LIVE LOCATION LINK ---
        lat = bus_details.get('lat')
        lon = bus_details.get('lon')
        maps_link = f"https://maps.google.com/?q={lat},{lon}" if lat is not None and lon is not None else "Not available"

        # Get the correct message template based on language
        message_template = SMS_TRANSLATIONS.get(language, SMS_TRANSLATIONS['en-IN'])
        
        # Format the message using the chosen template
        message_body = message_template.format(
            bus_number=bus_details.get('busNumber', 'N/A'),
            route=bus_details.get('route', 'N/A'),
            seats=bus_details.get('availableSeats', 'N/A'),
            weather=sanitized_weather,
            link=maps_link
        )

        message = twilio_client.messages.create(
            body=message_body,
            from_=TWILIO_PHONE_NUMBER,
            to=phone_number
        )
        
        print(f"SMS sent successfully to {phone_number} in {language}, SID: {message.sid}")
        return jsonify({'success': True, 'message': 'SMS sent successfully!'})

    except Exception as e:
        print(f"Error sending SMS: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


if __name__ == '__main__':

    app.run(
        host='0.0.0.0',
        port=int(os.environ.get('PORT', 5000)),
        debug=os.environ.get('FLASK_DEBUG', '').lower() in {'1', 'true', 'yes'},
    )




