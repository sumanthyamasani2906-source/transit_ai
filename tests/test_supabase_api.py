import unittest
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
        transit_app.SUPABASE_URL = "https://example.supabase.co"
        transit_app.SUPABASE_SERVICE_ROLE_KEY = "test-service-key"
        transit_app.SUPABASE_ANON_KEY = "test-anon-key"
        transit_app.ADMIN_EMAILS = {"admin@example.com"}

    def tearDown(self):
        transit_app.SUPABASE_URL = self.original_url
        transit_app.SUPABASE_SERVICE_ROLE_KEY = self.original_key
        transit_app.SUPABASE_ANON_KEY = self.original_anon_key
        transit_app.ADMIN_EMAILS = self.original_admin_emails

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

    def test_passenger_auth_requires_anon_key(self):
        transit_app.SUPABASE_ANON_KEY = ""
        response = self.client.post(
            "/api/passenger/login",
            json={"email": "rider@example.com", "password": "a-secure-password"},
        )
        self.assertEqual(response.status_code, 503)
        self.assertIn("SUPABASE_ANON_KEY", response.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
