import unittest
from unittest.mock import patch

import app as transit_app
from werkzeug.security import generate_password_hash


class SupabaseApiTests(unittest.TestCase):
    def setUp(self):
        self.client = transit_app.app.test_client()
        self.original_url = transit_app.SUPABASE_URL
        self.original_key = transit_app.SUPABASE_SERVICE_ROLE_KEY
        transit_app.SUPABASE_URL = "https://example.supabase.co"
        transit_app.SUPABASE_SERVICE_ROLE_KEY = "test-service-key"

    def tearDown(self):
        transit_app.SUPABASE_URL = self.original_url
        transit_app.SUPABASE_SERVICE_ROLE_KEY = self.original_key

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


if __name__ == "__main__":
    unittest.main()
