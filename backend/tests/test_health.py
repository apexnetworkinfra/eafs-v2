import os
import unittest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from app.main import app

class HealthTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_database_outage_is_safe(self):
        import psycopg
        with patch.dict(os.environ, {"DATABASE_URL":"test"}), patch("app.db.psycopg.connect", side_effect=psycopg.OperationalError("private details")):
            response=self.client.post("/api/v1/auth/login",json={"email":"user@example.test","password":"anything"})
        self.assertEqual(response.status_code,503)
        self.assertNotIn("private details",response.text)

    def test_live(self):
        response = self.client.get("/health/live")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_missing_configuration_is_not_ready(self):
        with patch.dict(os.environ, {}, clear=True):
            response = self.client.get("/health/ready")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "not_ready"})

    def test_schema_is_required(self):
        connection = MagicMock()
        connection.__enter__.return_value.execute.return_value.fetchone.return_value = None
        with patch.dict(os.environ, {"DATABASE_URL": "test"}), patch("app.main.psycopg.connect", return_value=connection):
            self.assertEqual(self.client.get("/health/ready").status_code, 503)

    def test_ready_with_schema(self):
        connection = MagicMock()
        connection.__enter__.return_value.execute.return_value.fetchone.return_value = (1,)
        with patch.dict(os.environ, {"DATABASE_URL": "test"}), patch("app.main.psycopg.connect", return_value=connection):
            self.assertEqual(self.client.get("/health/ready").status_code, 200)

if __name__ == "__main__":
    unittest.main()
