import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import system


class SystemAdminLoginTest(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(system.create_router("1.0.3"))
        self.client = TestClient(app)

    def test_admin_login_requires_matching_username_and_password(self):
        config = type("LoginConfig", (), {
            "admin_username": "fantuantuan",
            "auth_key": "fantuantuan123",
        })()
        with (
            patch.object(system, "require_identity", return_value={
                "id": "admin", "name": "fantuantuan", "role": "admin",
            }),
            patch.object(system, "config", config),
        ):
            wrong_password = self.client.post(
                "/auth/login",
                json={"username": "fantuantuan", "password": "old-password"},
                headers={"Authorization": "Bearer old-password"},
            )
            wrong_username = self.client.post(
                "/auth/login",
                json={"username": "other", "password": "fantuantuan123"},
                headers={"Authorization": "Bearer fantuantuan123"},
            )
            success = self.client.post(
                "/auth/login",
                json={"username": "fantuantuan", "password": "fantuantuan123"},
                headers={"Authorization": "Bearer fantuantuan123"},
            )

        self.assertEqual(wrong_password.status_code, 401)
        self.assertEqual(wrong_username.status_code, 401)
        self.assertEqual(success.status_code, 200)
        self.assertTrue(success.json()["authenticated"])
        self.assertEqual(success.json()["name"], "fantuantuan")


if __name__ == "__main__":
    unittest.main()
