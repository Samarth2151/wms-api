"""Focused API tests for authentication and strict administrator access."""

from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from .models import User


class AuthenticationAndUserManagementTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="warehouse-admin",
            password="admin-password-123",
            role=User.Role.ADMIN,
        )
        self.auditor = User.objects.create_user(
            username="warehouse-auditor",
            password="auditor-password-123",
            role=User.Role.AUDITOR,
        )
        self.technician = User.objects.create_user(
            username="warehouse-technician",
            password="technician-password-123",
            role=User.Role.TECHNICIAN,
        )

    def test_login_returns_tokens_and_me_returns_authenticated_profile(self):
        response = self.client.post(
            reverse("auth-login"),
            {"username": self.admin.username, "password": "admin-password-123"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.assertEqual(
            response.data["user"],
            {
                "id": self.admin.id,
                "username": self.admin.username,
                "role": User.Role.ADMIN,
                "is_active": True,
            },
        )

        refresh_response = self.client.post(
            reverse("auth-refresh"),
            {"refresh": response.data["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_response.status_code, status.HTTP_200_OK)
        self.assertIn("access", refresh_response.data)

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {response.data['access']}"
        )
        profile = self.client.get(reverse("auth-me"))
        self.assertEqual(profile.status_code, status.HTTP_200_OK)
        self.assertEqual(profile.data["role"], User.Role.ADMIN)
        self.assertEqual(profile.data["username"], self.admin.username)

    def test_login_rejects_invalid_credentials_and_inactive_users(self):
        invalid_credentials = self.client.post(
            reverse("auth-login"),
            {"username": self.admin.username, "password": "wrong-password"},
            format="json",
        )
        self.assertEqual(
            invalid_credentials.status_code, status.HTTP_401_UNAUTHORIZED
        )
        self.assertEqual(invalid_credentials.data["error"]["code"], "unauthorized")

        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])
        inactive_login = self.client.post(
            reverse("auth-login"),
            {"username": self.admin.username, "password": "admin-password-123"},
            format="json",
        )
        self.assertEqual(inactive_login.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_admin_can_create_update_password_and_delete_a_user(self):
        self.client.force_authenticate(user=self.admin)
        create_response = self.client.post(
            reverse("user-list"),
            {
                "username": "new-operator",
                "password": "initial-password-1",
                "role": User.Role.AUDITOR,
            },
            format="json",
        )

        self.assertEqual(create_response.status_code, status.HTTP_201_CREATED)
        self.assertNotIn("password", create_response.data)
        created_user = User.objects.get(username="new-operator")
        self.assertTrue(created_user.check_password("initial-password-1"))

        detail_url = reverse("user-detail", args=[created_user.id])
        update_response = self.client.patch(
            detail_url,
            {
                "role": User.Role.TECHNICIAN,
                "is_active": False,
                "password": "replacement-password-2",
            },
            format="json",
        )
        self.assertEqual(update_response.status_code, status.HTTP_200_OK)
        self.assertNotIn("password", update_response.data)

        created_user.refresh_from_db()
        self.assertEqual(created_user.role, User.Role.TECHNICIAN)
        self.assertFalse(created_user.is_active)
        self.assertTrue(created_user.check_password("replacement-password-2"))

        delete_response = self.client.delete(detail_url)
        self.assertEqual(delete_response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(User.objects.filter(pk=created_user.pk).exists())

    def test_admin_user_list_is_ordered_and_never_includes_passwords(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get(reverse("user-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [item["id"] for item in response.data],
            sorted(user.id for user in (self.admin, self.auditor, self.technician)),
        )
        self.assertEqual(
            set(response.data[0]),
            {"id", "username", "role", "is_active", "date_joined"},
        )
        self.assertNotIn("password", response.data[0])

    def test_admin_cannot_demote_deactivate_or_delete_self(self):
        self.client.force_authenticate(user=self.admin)
        detail_url = reverse("user-detail", args=[self.admin.id])

        demote_response = self.client.patch(
            detail_url, {"role": User.Role.AUDITOR}, format="json"
        )
        self.assertEqual(demote_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(demote_response.data["error"]["code"], "bad_request")

        deactivate_response = self.client.patch(
            detail_url, {"is_active": False}, format="json"
        )
        self.assertEqual(
            deactivate_response.status_code, status.HTTP_400_BAD_REQUEST
        )

        delete_response = self.client.delete(detail_url)
        self.assertEqual(delete_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())

    def test_auditors_and_technicians_are_forbidden_from_user_management(self):
        for user in (self.auditor, self.technician):
            with self.subTest(role=user.role):
                self.client.force_authenticate(user=user)
                list_response = self.client.get(reverse("user-list"))
                create_response = self.client.post(
                    reverse("user-list"),
                    {
                        "username": "not-allowed",
                        "password": "valid-password-1",
                        "role": User.Role.AUDITOR,
                    },
                    format="json",
                )

                self.assertEqual(list_response.status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(list_response.data["error"]["code"], "forbidden")
                self.assertEqual(
                    create_response.status_code, status.HTTP_403_FORBIDDEN
                )
                self.assertFalse(User.objects.filter(username="not-allowed").exists())

    def test_user_create_validation_and_not_found_errors_use_json_envelope(self):
        self.client.force_authenticate(user=self.admin)
        duplicate_username = self.client.post(
            reverse("user-list"),
            {
                "username": self.auditor.username.upper(),
                "password": "valid-password-1",
                "role": User.Role.AUDITOR,
            },
            format="json",
        )
        self.assertEqual(duplicate_username.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("error", duplicate_username.data)

        short_password = self.client.post(
            reverse("user-list"),
            {
                "username": "short-password-user",
                "password": "short",
                "role": User.Role.AUDITOR,
            },
            format="json",
        )
        self.assertEqual(short_password.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("fields", short_password.data["error"])

        missing_user = self.client.patch(
            reverse("user-detail", args=[999999]),
            {"role": User.Role.TECHNICIAN},
            format="json",
        )
        self.assertEqual(missing_user.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(missing_user.data["error"]["code"], "not_found")

    def test_anonymous_user_management_request_returns_json_401(self):
        response = self.client.get(reverse("user-list"))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(response.data["error"]["code"], "unauthorized")
