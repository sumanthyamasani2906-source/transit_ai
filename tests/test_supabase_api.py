import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import app as transit_app
from werkzeug.security import generate_password_hash


class SupabaseApiTests(unittest.TestCase):
    def setUp(self):
        self.client = transit_app.app.test_client()
        self.original_url = transit_app.SUPABASE_URL
        self.original_key = transit_app.SUPABASE_SERVICE_ROLE_KEY
        self.original_anon_key = transit_app.SUPABASE_ANON_KEY
        self.original_admin_emails = transit_app.ADMIN_EMAILS
        self.original_place_search_cache = transit_app._place_search_cache
        self.original_place_reverse_cache = transit_app._place_reverse_cache
        self.original_last_place_search_at = transit_app._last_place_search_at
        transit_app.SUPABASE_URL = "https://example.supabase.co"
        transit_app.SUPABASE_SERVICE_ROLE_KEY = "test-service-key"
        transit_app.SUPABASE_ANON_KEY = "test-anon-key"
        transit_app.ADMIN_EMAILS = {"admin@example.com"}
        transit_app._place_search_cache = {}
        transit_app._place_reverse_cache = {}
        transit_app._last_place_search_at = 0.0

    def tearDown(self):
        transit_app.SUPABASE_URL = self.original_url
        transit_app.SUPABASE_SERVICE_ROLE_KEY = self.original_key
        transit_app.SUPABASE_ANON_KEY = self.original_anon_key
        transit_app.ADMIN_EMAILS = self.original_admin_emails
        transit_app._place_search_cache = self.original_place_search_cache
        transit_app._place_reverse_cache = self.original_place_reverse_cache
        transit_app._last_place_search_at = self.original_last_place_search_at

    def add_passenger_session(self):
        with self.client.session_transaction() as browser_session:
            browser_session["passenger_id"] = "8d0a3f12-625f-46cb-a4f1-8ac98ccf92f0"
            browser_session["passenger_email"] = "rider@example.com"

    def scheduled_departure(self):
        return (datetime.now(timezone.utc) + timedelta(days=1)).replace(microsecond=0).isoformat()

    def schedule_row(self, departure_at=None):
        return {
            "id": "39e8f63c-5dc9-492b-8f04-6cc31f4194d0",
            "bus_id": "574c0d69-d976-42fc-a7ac-a7d43c46b89b",
            "departure_at": departure_at or self.scheduled_departure(),
            "seat_capacity": 5,
            "status": "scheduled",
        }

    def schedule_bus_row(self):
        return {
            "id": "574c0d69-d976-42fc-a7ac-a7d43c46b89b",
            "bus_number": "101",
            "source": "Madurai",
            "destination": "Chennai",
            "stops": ["Trichy"],
            "status": "active",
            "total_seats": 40,
        }

    def schedule_table_response(self, table, method, params=None, payload=None, seat_rows=None):
        if table == "bus_schedules":
            return [self.schedule_row()] if method == "GET" else [self.schedule_row(payload["departure_at"])]
        if table == "buses":
            return [self.schedule_bus_row()]
        if table == "booking_seats":
            return seat_rows or []
        raise AssertionError(f"Unexpected table request: {table}")

    def test_landing_page_uses_transitai_brand_without_removed_intro(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"TRANSITAI", response.data)
        self.assertNotIn(b"TransitFlow", response.data)
        self.assertNotIn(b"Go straight to the tools", response.data)

    def test_admin_registration_is_limited_to_allowlisted_emails(self):
        with patch.object(transit_app, "_supabase_auth_request") as auth_request:
            response = self.client.post(
                "/api/admin/register",
                json={
                    "email": "other@example.com",
                    "password": "a-secure-password",
                    "passwordConfirmation": "a-secure-password",
                },
            )

        self.assertEqual(response.status_code, 403)
        auth_request.assert_not_called()

    def test_allowlisted_admin_can_register_and_start_admin_session(self):
        auth_response = Mock(
            status_code=200,
            json=Mock(return_value={
                "access_token": "private-admin-token",
                "user": {"id": "admin-id", "email": "admin@example.com"},
            }),
        )
        with patch.object(transit_app, "_supabase_auth_request", return_value=auth_response) as auth_request:
            response = self.client.post(
                "/api/admin/register",
                json={
                    "email": "ADMIN@example.com",
                    "password": "a-secure-password",
                    "passwordConfirmation": "a-secure-password",
                },
            )
            protected_response = self.client.get("/admin_dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"success": True, "authenticated": True})
        self.assertNotIn(b"private-admin-token", response.data)
        self.assertEqual(auth_request.call_args.args[0], "signup")
        self.assertEqual(protected_response.status_code, 200)

    def test_admin_login_requires_allowlisted_email_and_valid_supabase_auth(self):
        with patch.object(transit_app, "_supabase_auth_request") as auth_request:
            denied = self.client.post(
                "/admin_login",
                json={"email": "other@example.com", "password": "a-secure-password"},
            )
        self.assertEqual(denied.status_code, 403)
        auth_request.assert_not_called()

        auth_response = Mock(
            status_code=200,
            json=Mock(return_value={
                "access_token": "private-admin-token",
                "user": {"id": "admin-id", "email": "admin@example.com"},
            }),
        )
        with patch.object(transit_app, "_supabase_auth_request", return_value=auth_response) as auth_request:
            response = self.client.post(
                "/admin_login",
                json={"email": "admin@example.com", "password": "a-secure-password"},
            )
            protected_response = self.client.get("/admin_dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"private-admin-token", response.data)
        self.assertEqual(auth_request.call_args.args[0], "token?grant_type=password")
        self.assertEqual(protected_response.status_code, 200)

    def test_passenger_portal_requires_a_session(self):
        response = self.client.get("/user")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Create account", response.data)
        self.assertNotIn(b"Bus Assistant", response.data)

        with self.client.session_transaction() as browser_session:
            browser_session["passenger_id"] = "passenger-id"
            browser_session["passenger_email"] = "rider@example.com"
        response = self.client.get("/user")

        self.assertIn(b"Bus Assistant", response.data)
        self.assertIn(b"rider@example.com", response.data)
        self.assertNotIn(b"Create account", response.data)
        self.assertIn(b"/api/places/reverse?", response.data)
        self.assertIn(b"/api/places/search?", response.data)
        self.assertIn(b"/api/routes/driving?", response.data)
        self.assertNotIn(b"openrouteservice", response.data.lower())
        self.assertIn(b"Service timetable", response.data)
        self.assertIn(b"Book a trip", response.data)
        self.assertIn(b"booking-search-form", response.data)
        self.assertIn(b"passenger-booking.js", response.data)
        self.assertIn(b"tel:181", response.data)
        self.assertIn(b"tel:108", response.data)
        self.assertIn(b"tel:112", response.data)
        self.assertIn(b"tel:1033", response.data)

    def test_admin_schedule_page_requires_admin_session(self):
        self.assertEqual(self.client.get("/admin_schedules").status_code, 302)
        with self.client.session_transaction() as browser_session:
            browser_session["is_admin"] = True
        response = self.client.get("/admin_schedules")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Departure schedules", response.data)
        self.assertIn(b"admin-schedules.js", response.data)

    def test_passenger_registration_starts_session_without_returning_auth_token(self):
        auth_response = Mock(
            status_code=200,
            json=Mock(return_value={
                "access_token": "private-user-token",
                "user": {"id": "passenger-id", "email": "rider@example.com"},
            }),
        )
        with patch.object(transit_app.requests, "post", return_value=auth_response) as auth_request:
            response = self.client.post(
                "/api/passenger/register",
                json={
                    "email": "Rider@example.com",
                    "password": "a-secure-password",
                    "passwordConfirmation": "a-secure-password",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"success": True, "authenticated": True})
        self.assertNotIn(b"private-user-token", response.data)
        self.assertEqual(
            auth_request.call_args.args[0],
            "https://example.supabase.co/auth/v1/signup",
        )
        self.assertEqual(auth_request.call_args.kwargs["headers"]["apikey"], "test-anon-key")
        self.assertIn(b"Bus Assistant", self.client.get("/user").data)

    def test_passenger_registration_without_session_prompts_sign_in(self):
        auth_response = Mock(
            status_code=200,
            json=Mock(return_value={"user": {"id": "passenger-id", "email": "rider@example.com"}}),
        )
        with patch.object(transit_app.requests, "post", return_value=auth_response):
            response = self.client.post(
                "/api/passenger/register",
                json={
                    "email": "rider@example.com",
                    "password": "a-secure-password",
                    "passwordConfirmation": "a-secure-password",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["authenticated"])
        self.assertIn(b"sign in instead", response.data)
        self.assertNotIn(b"confirmation link", response.data)
        self.assertNotIn(b"Bus Assistant", self.client.get("/user").data)

    def test_passenger_login_sets_session_and_rejects_bad_credentials(self):
        auth_response = Mock(
            status_code=200,
            json=Mock(return_value={
                "access_token": "private-user-token",
                "user": {"id": "passenger-id", "email": "rider@example.com"},
            }),
        )
        with patch.object(transit_app.requests, "post", return_value=auth_response) as auth_request:
            response = self.client.post(
                "/api/passenger/login",
                json={"email": "Rider@example.com", "password": "a-secure-password"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            auth_request.call_args.args[0],
            "https://example.supabase.co/auth/v1/token?grant_type=password",
        )
        self.assertNotIn(b"private-user-token", response.data)
        self.assertIn(b"Bus Assistant", self.client.get("/user").data)

        auth_response.status_code = 400
        with patch.object(transit_app.requests, "post", return_value=auth_response):
            response = self.client.post(
                "/api/passenger/login",
                json={"email": "rider@example.com", "password": "wrong-password"},
            )
        self.assertEqual(response.status_code, 401)

    def test_public_bus_search_never_returns_password_hash(self):
        row = {
            "id": "bus-id",
            "bus_number": "101",
            "password_hash": generate_password_hash("driver-secret"),
            "status": "active",
            "stops": ["Central"],
            "updated_at": "2026-12-26T00:00:00Z",
        }
        with patch.object(transit_app, "_supabase_request", return_value=[row]):
            response = self.client.get("/api/buses/search?busNumber=101")

        self.assertEqual(response.status_code, 200)
        bus = response.get_json()[0]
        self.assertEqual(bus["objectId"], "bus-id")
        self.assertEqual(bus["stop1"], "Central")
        self.assertNotIn("password", bus)
        self.assertNotIn("password_hash", bus)

    def test_bus_route_coordinates_round_trip_without_changing_coordinate_order(self):
        route_stops = [
            {"name": "Madurai", "coordinates": [78.1234, 9.9876]},
            {"name": "Trichy", "coordinates": [78.7047, 10.7905]},
            {"name": "Chennai", "coordinates": [80.2707, 13.0827]},
        ]

        database_values = transit_app._bus_to_database({"routeStops": route_stops})
        bus = transit_app._bus_from_database({
            "id": "bus-id",
            "route_stops": database_values["route_stops"],
        })

        self.assertEqual(database_values["route_stops"], route_stops)
        self.assertEqual(bus["routeStops"], route_stops)

    def test_bus_route_coordinates_reject_invalid_longitude_or_latitude(self):
        with self.assertRaisesRegex(ValueError, "valid longitude/latitude ranges"):
            transit_app._bus_to_database({
                "routeStops": [
                    {"name": "Madurai", "coordinates": [181, 9.9]},
                    {"name": "Chennai", "coordinates": [80.2, 13.0]},
                ],
            })

    def test_passenger_service_list_requires_passenger_session(self):
        response = self.client.get("/api/passenger/services")
        self.assertEqual(response.status_code, 401)

    def test_passenger_service_list_returns_admin_routes_without_driver_phone(self):
        with self.client.session_transaction() as browser_session:
            browser_session["passenger_id"] = "passenger-id"
        row = {
            "id": "bus-id",
            "bus_number": "101",
            "number_plate": "TN-01-AB-1234",
            "driver_mobile": "+919876543210",
            "source": "Madurai",
            "destination": "Chennai",
            "stops": ["Trichy"],
            "status": "active",
            "current_lat": 13.08,
            "current_lon": 80.27,
            "available_seats": 12,
            "total_seats": 40,
            "updated_at": "2026-12-26T00:00:00Z",
        }
        with patch.object(transit_app, "_supabase_request", return_value=[row]) as supabase_request:
            response = self.client.get("/api/passenger/services")

        self.assertEqual(response.status_code, 200)
        service = response.get_json()[0]
        self.assertEqual(service["busNumber"], "101")
        self.assertEqual(service["stops"], ["Trichy"])
        self.assertEqual(service["currentLat"], 13.08)
        self.assertNotIn("driverMobile", service)
        self.assertNotIn("driver_mobile", supabase_request.call_args.kwargs["params"]["select"])

    def test_passenger_service_list_reports_malformed_provider_data(self):
        with self.client.session_transaction() as browser_session:
            browser_session["passenger_id"] = "passenger-id"
        with patch.object(transit_app, "_supabase_request", return_value={"unexpected": True}):
            response = self.client.get("/api/passenger/services")

        self.assertEqual(response.status_code, 502)
        self.assertIn("invalid response", response.get_json()["error"])

    def test_passenger_schedule_search_returns_route_and_seat_availability(self):
        self.add_passenger_session()
        schedule = self.schedule_row()
        departure_start = datetime.now(timezone.utc) + timedelta(hours=1)
        departure_end = departure_start + timedelta(days=1)

        def table_request(table, method, params=None, payload=None):
            if table == "bus_schedules":
                return [schedule]
            if table == "buses":
                return [self.schedule_bus_row()]
            if table == "booking_seats":
                return [{"schedule_id": schedule["id"], "seat_number": 2}]
            raise AssertionError(f"Unexpected table request: {table}")

        with patch.object(transit_app, "_supabase_table_request", side_effect=table_request):
            response = self.client.get(
                "/api/passenger/schedules",
                query_string={
                    "origin": "Madurai",
                    "destination": "Chennai",
                    "departureStart": departure_start.isoformat(),
                    "departureEnd": departure_end.isoformat(),
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.get_json()), 1)
        result = response.get_json()[0]
        self.assertEqual(result["busNumber"], "101")
        self.assertEqual(result["availableSeatNumbers"], [1, 3, 4, 5])
        self.assertEqual(result["bookedSeatCount"], 1)

    def test_passenger_schedule_search_and_bookings_require_authentication(self):
        response = self.client.get(
            "/api/passenger/schedules",
            query_string={
                "origin": "Madurai",
                "destination": "Chennai",
                "departureStart": self.scheduled_departure(),
                "departureEnd": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            },
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/api/passenger/bookings").status_code, 401)
        self.assertEqual(
            self.client.post("/api/passenger/bookings", json={}).status_code,
            401,
        )

    def test_passenger_booking_history_is_scoped_to_signed_in_passenger(self):
        self.add_passenger_session()
        booking_id = "12821072-63f4-4e77-9c0a-86d09f03c182"
        schedule = self.schedule_row()

        def table_request(table, method, params=None, payload=None):
            if table == "passenger_bookings":
                return [{
                    "id": booking_id,
                    "booking_reference": "A1B2C3D4E5",
                    "schedule_id": schedule["id"],
                    "passenger_name": "Rider Name",
                    "passenger_phone": "9876543210",
                    "status": "reserved",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }]
            if table == "bus_schedules":
                return [schedule]
            if table == "buses":
                return [self.schedule_bus_row()]
            if table == "booking_seats":
                if "booking_id" in params:
                    return [{"booking_id": booking_id, "seat_number": 3}]
                return [{"schedule_id": schedule["id"], "seat_number": 3}]
            raise AssertionError(f"Unexpected table request: {table}")

        with patch.object(transit_app, "_supabase_table_request", side_effect=table_request) as provider:
            response = self.client.get("/api/passenger/bookings")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()[0]["seatNumbers"], [3])
        booking_query = next(
            call for call in provider.call_args_list
            if call.args[0] == "passenger_bookings"
        )
        self.assertEqual(
            booking_query.kwargs["params"]["passenger_id"],
            "eq.8d0a3f12-625f-46cb-a4f1-8ac98ccf92f0",
        )

    def test_passenger_booking_reserves_seats_through_atomic_rpc(self):
        self.add_passenger_session()
        schedule = self.schedule_row()
        with patch.object(
            transit_app,
            "_supabase_table_request",
            side_effect=lambda table, method, params=None, payload=None: self.schedule_table_response(
                table, method, params, payload, [{"schedule_id": schedule["id"], "seat_number": 2}]
            ),
        ), patch.object(
            transit_app,
            "_supabase_rpc_request",
            return_value={
                "bookingId": "12821072-63f4-4e77-9c0a-86d09f03c182",
                "bookingReference": "A1B2C3D4E5",
                "scheduleId": schedule["id"],
                "departureAt": schedule["departure_at"],
                "busNumber": "101",
                "passengerName": "Rider Name",
                "seatNumbers": [1],
                "status": "reserved",
            },
        ) as reserve:
            response = self.client.post(
                "/api/passenger/bookings",
                json={
                    "scheduleId": schedule["id"],
                    "seatNumbers": [1],
                    "passengerName": "Rider Name",
                    "passengerPhone": "+91 98765 43210",
                },
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["bookingReference"], "A1B2C3D4E5")
        self.assertEqual(response.get_json()["seatNumbers"], [1])
        reserve.assert_called_once_with(
            "reserve_bus_seats",
            {
                "p_passenger_id": "8d0a3f12-625f-46cb-a4f1-8ac98ccf92f0",
                "p_passenger_email": "rider@example.com",
                "p_schedule_id": schedule["id"],
                "p_passenger_name": "Rider Name",
                "p_passenger_phone": "+91 98765 43210",
                "p_seat_numbers": [1],
            },
        )

    def test_passenger_booking_rejects_reserved_duplicate_or_excess_seats(self):
        self.add_passenger_session()
        schedule = self.schedule_row()
        with patch.object(
            transit_app,
            "_supabase_table_request",
            side_effect=lambda table, method, params=None, payload=None: self.schedule_table_response(
                table, method, params, payload, [{"schedule_id": schedule["id"], "seat_number": 2}]
            ),
        ), patch.object(transit_app, "_supabase_rpc_request") as reserve:
            taken = self.client.post(
                "/api/passenger/bookings",
                json={
                    "scheduleId": schedule["id"],
                    "seatNumbers": [2],
                    "passengerName": "Rider Name",
                    "passengerPhone": "9876543210",
                },
            )
            duplicate = self.client.post(
                "/api/passenger/bookings",
                json={
                    "scheduleId": schedule["id"],
                    "seatNumbers": [1, 1],
                    "passengerName": "Rider Name",
                    "passengerPhone": "9876543210",
                },
            )
            too_many = self.client.post(
                "/api/passenger/bookings",
                json={
                    "scheduleId": schedule["id"],
                    "seatNumbers": [1, 2, 3, 4, 5, 6, 7],
                    "passengerName": "Rider Name",
                    "passengerPhone": "9876543210",
                },
            )

        self.assertEqual(taken.status_code, 409)
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(too_many.status_code, 400)
        reserve.assert_not_called()

    def test_admin_can_add_schedule_without_mutating_bus_record(self):
        with self.client.session_transaction() as browser_session:
            browser_session["is_admin"] = True
        schedule = self.schedule_row()
        bus = self.schedule_bus_row()

        def table_request(table, method, params=None, payload=None):
            if table == "buses":
                return [bus]
            if table == "bus_schedules":
                return [dict(
                    schedule,
                    departure_at=payload["departure_at"],
                    seat_capacity=payload["seat_capacity"],
                )]
            if table == "booking_seats":
                return []
            raise AssertionError(f"Unexpected table request: {table}")

        with patch.object(transit_app, "_supabase_table_request", side_effect=table_request) as provider:
            response = self.client.post(
                "/api/admin/schedules",
                json={
                    "busId": bus["id"],
                    "departureAt": self.scheduled_departure(),
                    "seatCapacity": 35,
                },
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["seatCapacity"], 35)
        schedule_create = next(
            call for call in provider.call_args_list
            if call.args[0] == "bus_schedules" and call.args[1] == "POST"
        )
        self.assertEqual(schedule_create.kwargs["payload"]["seat_capacity"], 35)
        self.assertFalse(any(call.args[0] == "buses" and call.args[1] in {"POST", "PATCH"} for call in provider.call_args_list))

    def test_driver_token_can_update_only_driver_fields(self):
        row = {
            "id": "bus-id",
            "bus_number": "101",
            "password_hash": generate_password_hash("driver-secret"),
            "status": "active",
            "stops": [],
        }
        with patch.object(transit_app, "_supabase_request", return_value=[row]) as supabase_request:
            login = self.client.post(
                "/api/driver_login",
                json={"busNumber": "101", "password": "driver-secret"},
            )
            token = login.get_json()["driverToken"]
            response = self.client.patch(
                "/api/buses/bus-id",
                headers={"Authorization": f"Bearer {token}"},
                json={"currentLat": 12.5, "status": "inactive"},
            )

        self.assertEqual(login.status_code, 200)
        self.assertEqual(response.status_code, 200)
        update_payload = supabase_request.call_args.kwargs["payload"]
        self.assertEqual(update_payload["current_lat"], 12.5)
        self.assertNotIn("status", update_payload)

    def test_admin_bus_list_requires_admin_session(self):
        response = self.client.get("/api/buses")
        self.assertEqual(response.status_code, 401)

    def test_unconfigured_supabase_returns_actionable_error(self):
        transit_app.SUPABASE_URL = ""
        transit_app.SUPABASE_SERVICE_ROLE_KEY = ""
        response = self.client.get("/api/buses/search?busNumber=101")
        self.assertEqual(response.status_code, 503)
        self.assertIn("SUPABASE_URL", response.get_json()["error"])

    def test_supabase_rejection_points_to_schema_and_render_logs(self):
        with patch.object(
            transit_app,
            "_supabase_request",
            side_effect=transit_app.SupabaseRequestError("Supabase rejected the request."),
        ):
            response = self.client.get("/api/buses/search?busNumber=101")

        self.assertEqual(response.status_code, 502)
        self.assertIn("Render logs", response.get_json()["error"])
        self.assertIn("supabase/schema.sql", response.get_json()["error"])

    def test_passenger_auth_requires_anon_key(self):
        transit_app.SUPABASE_ANON_KEY = ""
        response = self.client.post(
            "/api/passenger/login",
            json={"email": "rider@example.com", "password": "a-secure-password"},
        )
        self.assertEqual(response.status_code, 503)
        self.assertIn("SUPABASE_ANON_KEY", response.get_json()["error"])

    def test_place_search_rejects_short_queries_without_calling_provider(self):
        with patch.object(transit_app.requests, "get") as provider:
            response = self.client.get("/api/places/search?q=IN")

        self.assertEqual(response.status_code, 400)
        provider.assert_not_called()

    def test_place_search_normalizes_nominatim_results(self):
        provider_response = Mock(json=Mock(return_value=[{
            "name": "Tirupati",
            "display_name": "Tirupati, Andhra Pradesh, India",
            "lon": "79.4192",
            "lat": "13.6288",
        }]))
        with patch.object(transit_app.requests, "get", return_value=provider_response) as provider:
            response = self.client.get("/api/places/search?q=Tirupati")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["features"], [{
            "name": "Tirupati",
            "label": "Tirupati, Andhra Pradesh, India",
            "coordinates": [79.4192, 13.6288],
        }])
        self.assertEqual(
            provider.call_args.args[0],
            "https://nominatim.openstreetmap.org/search",
        )
        self.assertEqual(provider.call_args.kwargs["params"]["countrycodes"], "in")

    def test_place_search_reports_malformed_provider_response(self):
        provider_response = Mock(json=Mock(return_value={"error": "unexpected"}))
        with patch.object(transit_app.requests, "get", return_value=provider_response):
            response = self.client.get("/api/places/search?q=Tirupati")

        self.assertEqual(response.status_code, 502)
        self.assertIn("invalid response", response.get_json()["error"])

    def test_place_search_falls_back_to_open_meteo_when_nominatim_is_unavailable(self):
        fallback_response = Mock(json=Mock(return_value={
            "results": [{
                "name": "Tirupati",
                "latitude": 13.63551,
                "longitude": 79.41989,
                "admin2": "Tirupati",
                "admin1": "Andhra Pradesh",
                "country": "India",
                "country_code": "IN",
            }],
        }))
        with patch.object(
            transit_app.requests,
            "get",
            side_effect=[transit_app.requests.RequestException("Nominatim unavailable"), fallback_response],
        ) as provider:
            response = self.client.get("/api/places/search?q=Tirupati")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["features"][0], {
            "name": "Tirupati",
            "label": "Tirupati, Tirupati, Andhra Pradesh, India",
            "coordinates": [79.41989, 13.63551],
        })
        self.assertEqual(provider.call_count, 2)
        self.assertEqual(provider.call_args.args[0], "https://geocoding-api.open-meteo.com/v1/search")

    def test_reverse_place_search_normalizes_city_name(self):
        provider_response = Mock(json=Mock(return_value={
            "address": {"city": "Chennai", "state": "Tamil Nadu"},
        }))
        with patch.object(transit_app.requests, "get", return_value=provider_response) as provider:
            response = self.client.get("/api/places/reverse?lat=13.08&lon=80.27")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"name": "Chennai"})
        self.assertEqual(
            provider.call_args.args[0],
            "https://nominatim.openstreetmap.org/reverse",
        )
        self.assertEqual(provider.call_args.kwargs["params"]["lat"], 13.08)
        self.assertEqual(provider.call_args.kwargs["params"]["lon"], 80.27)

    def test_reverse_place_search_rejects_invalid_coordinates_without_calling_provider(self):
        with patch.object(transit_app.requests, "get") as provider:
            response = self.client.get("/api/places/reverse?lat=91&lon=80.27")

        self.assertEqual(response.status_code, 400)
        provider.assert_not_called()

    def test_reverse_place_search_reports_provider_failures(self):
        with patch.object(
            transit_app.requests,
            "get",
            side_effect=transit_app.requests.RequestException("Nominatim unavailable"),
        ):
            response = self.client.get("/api/places/reverse?lat=13.08&lon=80.27")

        self.assertEqual(response.status_code, 502)
        self.assertIn("temporarily unavailable", response.get_json()["error"])

    def test_driving_route_normalizes_osrm_result(self):
        provider_response = Mock(json=Mock(return_value={
            "routes": [{
                "distance": 12500,
                "duration": 900,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[79.4, 13.6], [79.5, 13.7]],
                },
            }],
        }))
        with patch.object(transit_app.requests, "get", return_value=provider_response) as provider:
            response = self.client.get(
                "/api/routes/driving?startLon=79.4&startLat=13.6"
                "&endLon=79.5&endLat=13.7"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["features"][0]["geometry"]["coordinates"],
            [[79.4, 13.6], [79.5, 13.7]],
        )
        self.assertEqual(
            response.get_json()["features"][0]["properties"]["summary"]["distance"],
            12500,
        )
        self.assertEqual(
            response.get_json()["features"][0]["properties"]["summary"]["duration"],
            900,
        )
        self.assertIn(
            "79.4,13.6;79.5,13.7",
            provider.call_args.args[0],
        )

    def test_driving_route_supports_multiple_waypoints(self):
        provider_response = Mock(json=Mock(return_value={
            "routes": [{
                "distance": 25000,
                "duration": 1800,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[79.4, 13.6], [79.45, 13.65], [79.5, 13.7]],
                },
            }],
        }))
        with patch.object(transit_app.requests, "get", return_value=provider_response) as provider:
            response = self.client.get(
                "/api/routes/driving?coordinates=79.4%2C13.6%3B79.45%2C13.65%3B79.5%2C13.7"
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "79.4,13.6;79.45,13.65;79.5,13.7",
            provider.call_args.args[0],
        )

    def test_driving_route_rejects_invalid_coordinates_without_calling_provider(self):
        with patch.object(transit_app.requests, "get") as provider:
            response = self.client.get(
                "/api/routes/driving?startLon=200&startLat=13.6"
                "&endLon=79.5&endLat=13.7"
            )

        self.assertEqual(response.status_code, 400)
        provider.assert_not_called()

    def test_driving_route_reports_malformed_provider_response(self):
        provider_response = Mock(json=Mock(return_value={
            "routes": [{"distance": 1000, "geometry": {"type": "Point", "coordinates": []}}],
        }))
        with patch.object(transit_app.requests, "get", return_value=provider_response):
            response = self.client.get(
                "/api/routes/driving?startLon=79.4&startLat=13.6"
                "&endLon=79.5&endLat=13.7"
            )

        self.assertEqual(response.status_code, 502)
        self.assertIn("invalid response", response.get_json()["error"])

    def test_driving_route_reports_osrm_no_route(self):
        provider_response = Mock(json=Mock(return_value={
            "code": "NoRoute",
            "routes": None,
        }))
        with patch.object(transit_app.requests, "get", return_value=provider_response):
            response = self.client.get(
                "/api/routes/driving?startLon=79.4&startLat=13.6"
                "&endLon=79.5&endLat=13.7"
            )

        self.assertEqual(response.status_code, 404)
        self.assertIn("No driving route", response.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
