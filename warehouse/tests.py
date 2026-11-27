"""Focused API tests for authentication and strict administrator access."""

import os
from datetime import timedelta, timezone as datetime_timezone
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command, CommandError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from .models import OccupancyHistory, Pallet, Shuttle, StorageLocation, User


DEMO_ENV = {
    "EVAL_ADMIN_USERNAME": "demo_admin",
    "EVAL_ADMIN_PASSWORD": "test-only-admin-password",
    "EVAL_AUDITOR_USERNAME": "demo_auditor",
    "EVAL_AUDITOR_PASSWORD": "test-only-auditor-password",
    "EVAL_TECHNICIAN_USERNAME": "demo_technician",
    "EVAL_TECHNICIAN_PASSWORD": "test-only-technician-password",
}


class ServiceReadinessTests(APITestCase):
    def test_root_and_health_endpoints_are_public(self):
        expected_payload = {"status": "ok", "service": "wms-api"}
        for path in ("/", "/health/"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(response.data, expected_payload)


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
        self.shuttle = Shuttle.objects.create(
            identifier="SHUTTLE-01",
            battery_percentage=92,
        )

    def load_payload(
        self,
        *,
        destination="A2",
        pallet_number="PALLET-001",
        barcode="BC-001",
        quantity=3,
    ):
        return {
            "destination": destination,
            "pallet_number": pallet_number,
            "barcode": barcode,
            "item_name": "Steel fasteners",
            "quantity": quantity,
        }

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

    def test_admin_and_technician_can_load_and_unload_storage_pallets(self):
        for user, location_code in (
            (self.admin, "B2"),
            (self.technician, "E5"),
        ):
            with self.subTest(role=user.role, location=location_code):
                self.client.force_authenticate(user=user)
                warehouse_before = self.client.get(reverse("warehouse"))
                self.assertEqual(warehouse_before.status_code, status.HTTP_200_OK)
                self.assertEqual(len(warehouse_before.data["locations"]), 25)

                load_response = self.client.post(
                    reverse("warehouse-load"),
                    self.load_payload(
                        destination=f" {location_code.lower()} ",
                        pallet_number=f"PALLET-{location_code}",
                        barcode=f"BC-{location_code}",
                    ),
                    format="json",
                )
                self.assertEqual(load_response.status_code, status.HTTP_201_CREATED)
                self.assertEqual(
                    load_response.data["pallet"]["location_code"], location_code
                )
                self.assertEqual(
                    load_response.data["pallet"]["loaded_by_username"], user.username
                )
                self.assertEqual(load_response.data["summary"]["occupied_count"], 1)
                self.assertEqual(load_response.data["summary"]["free_count"], 23)

                location = next(
                    item
                    for item in self.client.get(reverse("warehouse")).data[
                        "locations"
                    ]
                    if item["code"] == location_code
                )
                self.assertEqual(location["status"], "OCCUPIED")
                self.assertEqual(
                    location["pallet"]["pallet_number"],
                    f"PALLET-{location_code}",
                )

                unload_response = self.client.post(
                    reverse("warehouse-unload"),
                    {"location": f" {location_code.lower()} "},
                    format="json",
                )
                self.assertEqual(unload_response.status_code, status.HTTP_200_OK)
                self.assertEqual(
                    unload_response.data["unloaded"]["freed_location"], location_code
                )
                self.assertEqual(unload_response.data["summary"]["occupied_count"], 0)
                self.assertEqual(unload_response.data["summary"]["free_count"], 24)
                freed_location = next(
                    item
                    for item in self.client.get(reverse("warehouse")).data[
                        "locations"
                    ]
                    if item["code"] == location_code
                )
                self.assertEqual(freed_location["status"], "FREE")
                self.assertIsNone(freed_location["pallet"])

        snapshot = OccupancyHistory.objects.get(date=timezone.now().date())
        self.assertEqual(snapshot.occupied_count, 0)
        self.assertEqual(snapshot.free_count, 24)

    def test_invalid_and_conflicting_loads_return_clear_errors(self):
        self.client.force_authenticate(user=self.technician)

        transfer_point = self.client.post(
            reverse("warehouse-load"),
            self.load_payload(destination="A1"),
            format="json",
        )
        self.assertEqual(transfer_point.status_code, status.HTTP_400_BAD_REQUEST)

        first_load = self.client.post(
            reverse("warehouse-load"), self.load_payload(), format="json"
        )
        self.assertEqual(first_load.status_code, status.HTTP_201_CREATED)

        occupied = self.client.post(
            reverse("warehouse-load"),
            self.load_payload(
                destination="A2",
                pallet_number="PALLET-002",
                barcode="BC-002",
            ),
            format="json",
        )
        self.assertEqual(occupied.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(occupied.data["error"]["code"], "location_occupied")

        duplicate_number = self.client.post(
            reverse("warehouse-load"),
            self.load_payload(
                destination="B2",
                pallet_number="PALLET-001",
                barcode="BC-UNIQUE-1",
            ),
            format="json",
        )
        self.assertEqual(duplicate_number.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("pallet_number", duplicate_number.data["error"]["fields"])

        duplicate_barcode = self.client.post(
            reverse("warehouse-load"),
            self.load_payload(
                destination="C2",
                pallet_number="PALLET-UNIQUE-1",
                barcode="BC-001",
            ),
            format="json",
        )
        self.assertEqual(duplicate_barcode.status_code, status.HTTP_409_CONFLICT)
        self.assertIn("barcode", duplicate_barcode.data["error"]["fields"])

        for quantity in (0, -1):
            with self.subTest(quantity=quantity):
                invalid_quantity = self.client.post(
                    reverse("warehouse-load"),
                    self.load_payload(
                        destination="D2",
                        pallet_number=f"PALLET-{quantity}",
                        barcode=f"BC-{quantity}",
                        quantity=quantity,
                    ),
                    format="json",
                )
                self.assertEqual(
                    invalid_quantity.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )

    def test_unloading_transfer_or_empty_locations_is_rejected(self):
        self.client.force_authenticate(user=self.admin)

        transfer_point = self.client.post(
            reverse("warehouse-unload"), {"location": "A1"}, format="json"
        )
        self.assertEqual(transfer_point.status_code, status.HTTP_400_BAD_REQUEST)

        empty_slot = self.client.post(
            reverse("warehouse-unload"), {"location": "A2"}, format="json"
        )
        self.assertEqual(empty_slot.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(empty_slot.data["error"]["code"], "location_empty")

    def test_auditor_and_technician_access_matches_role_policy(self):
        self.client.force_authenticate(user=self.auditor)
        for route in ("warehouse-load", "warehouse-unload"):
            response = self.client.post(
                reverse(route),
                self.load_payload() if route == "warehouse-load" else {"location": "A2"},
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(response.data["error"]["code"], "forbidden")

        self.assertEqual(
            self.client.get(reverse("warehouse")).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.client.get(reverse("shuttle")).status_code,
            status.HTTP_200_OK,
        )
        dashboard = self.client.get(reverse("auditor-dashboard"))
        self.assertEqual(dashboard.status_code, status.HTTP_200_OK)
        self.assertEqual(dashboard.data["summary"]["total_storage"], 24)
        self.assertEqual(len(dashboard.data["history"]), 1)

        self.client.force_authenticate(user=self.technician)
        self.assertEqual(
            self.client.get(reverse("auditor-dashboard")).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get(reverse("shuttle")).status_code,
            status.HTTP_200_OK,
        )

    def test_unknown_storage_location_returns_json_404(self):
        self.client.force_authenticate(user=self.technician)
        response = self.client.post(
            reverse("warehouse-load"),
            self.load_payload(destination="Z9"),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.data["error"]["code"], "location_not_found")

    def test_shuttle_endpoint_returns_clear_404_when_no_shuttle_exists(self):
        self.shuttle.delete()
        self.client.force_authenticate(user=self.auditor)

        response = self.client.get(reverse("shuttle"))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.data["error"]["code"], "not_found")
        self.assertIn("No shuttle", response.data["error"]["message"])


class DemoSeedCommandTests(TestCase):
    def run_seed_demo(self):
        with patch.dict(os.environ, DEMO_ENV):
            call_command("seed_demo", stdout=StringIO())

    def test_seed_demo_creates_reproducible_idempotent_demo_data(self):
        # The data migration creates the floor for normal deployments. Remove
        # it in this isolated test database to verify the command can create it.
        StorageLocation.objects.all().delete()

        self.run_seed_demo()
        self.run_seed_demo()

        self.assertEqual(StorageLocation.objects.count(), 25)
        self.assertEqual(
            StorageLocation.objects.filter(
                location_type=StorageLocation.LocationType.STORAGE
            ).count(),
            24,
        )
        self.assertEqual(
            StorageLocation.objects.get(code="A1").location_type,
            StorageLocation.LocationType.TRANSFER,
        )

        demo_users = User.objects.filter(is_demo=True)
        self.assertEqual(demo_users.count(), 3)
        for username, role, password in (
            ("demo_admin", User.Role.ADMIN, DEMO_ENV["EVAL_ADMIN_PASSWORD"]),
            ("demo_auditor", User.Role.AUDITOR, DEMO_ENV["EVAL_AUDITOR_PASSWORD"]),
            (
                "demo_technician",
                User.Role.TECHNICIAN,
                DEMO_ENV["EVAL_TECHNICIAN_PASSWORD"],
            ),
        ):
            user = User.objects.get(username=username)
            self.assertEqual(user.role, role)
            self.assertTrue(user.is_active)
            self.assertEqual(user.is_staff, role == User.Role.ADMIN)
            self.assertTrue(user.check_password(password))

        self.assertEqual(Shuttle.objects.count(), 1)
        shuttle = Shuttle.objects.get(identifier="SHUTTLE-01")
        self.assertEqual(shuttle.status, Shuttle.ShuttleStatus.IDLE)
        self.assertEqual(shuttle.battery_percentage, 87)

        self.assertEqual(Pallet.objects.count(), 5)
        self.assertEqual(
            Pallet.objects.filter(loaded_by__username="demo_admin").count(),
            5,
        )
        self.assertEqual(
            Pallet.objects.values("pallet_number").distinct().count(),
            5,
        )
        self.assertEqual(Pallet.objects.values("barcode").distinct().count(), 5)

        today = timezone.now().astimezone(datetime_timezone.utc).date()
        self.assertEqual(OccupancyHistory.objects.count(), 7)
        today_snapshot = OccupancyHistory.objects.get(date=today)
        self.assertEqual(today_snapshot.occupied_count, 5)
        self.assertEqual(today_snapshot.free_count, 19)
        expected_history = {
            today - timedelta(days=days_ago): occupied
            for days_ago, occupied in zip(
                range(6, 0, -1), (8, 11, 10, 14, 12, 9), strict=True
            )
        }
        self.assertEqual(
            dict(
                OccupancyHistory.objects.filter(date__lt=today).values_list(
                    "date", "occupied_count"
                )
            ),
            expected_history,
        )

    def test_seed_demo_preserves_non_demo_user_and_pallet_on_repeat(self):
        self.run_seed_demo()
        non_demo_user = User.objects.create_user(
            username="warehouse_operator",
            password="non-demo-password-123",
            role=User.Role.TECHNICIAN,
        )
        non_demo_pallet = Pallet.objects.create(
            location=StorageLocation.objects.get(code="C5"),
            pallet_number="CUSTOMER-PALLET-01",
            barcode="CUSTOMER-BC-01",
            item_name="Customer-owned stock",
            quantity=7,
            loaded_by=non_demo_user,
        )

        self.run_seed_demo()

        non_demo_user.refresh_from_db()
        non_demo_pallet.refresh_from_db()
        self.assertFalse(non_demo_user.is_demo)
        self.assertEqual(non_demo_user.role, User.Role.TECHNICIAN)
        self.assertTrue(non_demo_user.check_password("non-demo-password-123"))
        self.assertEqual(non_demo_pallet.item_name, "Customer-owned stock")
        self.assertEqual(non_demo_pallet.location.code, "C5")
        self.assertEqual(User.objects.filter(is_demo=True).count(), 3)
        self.assertEqual(User.objects.count(), 4)
        self.assertEqual(Pallet.objects.count(), 6)
        self.assertEqual(
            Pallet.objects.filter(pallet_number__startswith="DEMO-").count(),
            5,
        )
        self.assertEqual(StorageLocation.objects.count(), 25)
        self.assertEqual(Shuttle.objects.count(), 1)
        self.assertEqual(OccupancyHistory.objects.count(), 7)

    def test_seed_demo_refuses_to_overwrite_a_non_demo_username_collision(self):
        existing_user = User.objects.create_user(
            username=DEMO_ENV["EVAL_ADMIN_USERNAME"],
            password="keep-this-account-password",
            role=User.Role.TECHNICIAN,
        )

        with patch.dict(os.environ, DEMO_ENV):
            with self.assertRaisesMessage(CommandError, "belongs to a non-demo user"):
                call_command("seed_demo", stdout=StringIO())

        existing_user.refresh_from_db()
        self.assertFalse(existing_user.is_demo)
        self.assertEqual(existing_user.role, User.Role.TECHNICIAN)
        self.assertTrue(existing_user.check_password("keep-this-account-password"))
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(Shuttle.objects.count(), 0)

    def test_seed_demo_requires_password_environment_variables(self):
        missing_passwords = {
            name: ""
            for name in (
                "EVAL_ADMIN_PASSWORD",
                "EVAL_AUDITOR_PASSWORD",
                "EVAL_TECHNICIAN_PASSWORD",
            )
        }
        with patch.dict(os.environ, {**DEMO_ENV, **missing_passwords}):
            with self.assertRaisesMessage(CommandError, "Set the EVAL_* environment variables"):
                call_command("seed_demo", stdout=StringIO())

        self.assertEqual(User.objects.count(), 0)
