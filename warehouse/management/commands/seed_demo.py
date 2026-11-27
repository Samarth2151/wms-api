"""Create or refresh safe demo data for local development and evaluation."""

import os
from datetime import datetime, timedelta, timezone

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from warehouse.models import OccupancyHistory, Pallet, Shuttle, StorageLocation, User
from warehouse.services import sync_today_occupancy


DEMO_USERS = (
    {
        "key": "admin",
        "role": User.Role.ADMIN,
        "is_staff": True,
    },
    {
        "key": "auditor",
        "role": User.Role.AUDITOR,
        "is_staff": False,
    },
    {
        "key": "technician",
        "role": User.Role.TECHNICIAN,
        "is_staff": False,
    },
)

SAMPLE_PALLETS = (
    ("B1", "DEMO-PALLET-001", "DEMO-BC-0001", "Industrial fasteners", 120),
    ("C2", "DEMO-PALLET-002", "DEMO-BC-0002", "Safety gloves", 48),
    ("D3", "DEMO-PALLET-003", "DEMO-BC-0003", "Packing cartons", 32),
    ("B4", "DEMO-PALLET-004", "DEMO-BC-0004", "Machine bearings", 64),
    ("E2", "DEMO-PALLET-005", "DEMO-BC-0005", "Cable reels", 15),
)

HISTORICAL_OCCUPANCY = (8, 11, 10, 14, 12, 9)
FLOOR_COLUMNS = "ABCDE"


class Command(BaseCommand):
    help = "Seed the warehouse grid and safe, idempotent demo records."

    def handle(self, *args, **options):
        accounts = self._read_demo_accounts()

        with transaction.atomic():
            self._seed_locations()
            demo_users = self._seed_users(accounts)
            self._seed_shuttle()
            pallets_seeded = self._seed_sample_pallets(demo_users["admin"])
            self._seed_history()
            sync_today_occupancy()

        self.stdout.write(
            self.style.SUCCESS(
                "Demo data is ready: 25 locations, 3 demo accounts, 1 shuttle, "
                f"and {'5 sample pallets' if pallets_seeded else 'existing pallets preserved'}."
            )
        )

    def _read_demo_accounts(self) -> list[dict[str, str | bool]]:
        accounts = []
        missing_passwords = []
        seen_usernames = set()

        for demo_user in DEMO_USERS:
            key = demo_user["key"]
            username_env = f"EVAL_{key.upper()}_USERNAME"
            password_env = f"EVAL_{key.upper()}_PASSWORD"
            username = (os.getenv(username_env) or f"demo_{key}").strip()
            password = os.getenv(password_env)

            if not username:
                raise CommandError(f"{username_env} must not be empty.")
            if len(username) > 150:
                raise CommandError(f"{username_env} cannot exceed 150 characters.")
            if username.casefold() in seen_usernames:
                raise CommandError(
                    "The three EVAL_*_USERNAME values must be distinct."
                )
            seen_usernames.add(username.casefold())
            if not password or not password.strip():
                missing_passwords.append(password_env)

            accounts.append(
                {
                    **demo_user,
                    "username": username,
                    "password": password or "",
                }
            )

        if missing_passwords:
            missing = ", ".join(missing_passwords)
            raise CommandError(
                f"Missing required demo password environment variable(s): {missing}. "
                "Set the EVAL_* environment variables before running seed_demo."
            )

        return accounts

    def _seed_locations(self) -> None:
        for row in range(1, 6):
            for column in FLOOR_COLUMNS:
                code = f"{column}{row}"
                StorageLocation.objects.update_or_create(
                    code=code,
                    defaults={
                        "column": column,
                        "row": row,
                        "location_type": (
                            StorageLocation.LocationType.TRANSFER
                            if code == "A1"
                            else StorageLocation.LocationType.STORAGE
                        ),
                    },
                )

    def _seed_users(self, accounts: list[dict[str, str | bool]]) -> dict[str, User]:
        users = {}
        for account in accounts:
            username = str(account["username"])
            self._ensure_username_is_available(username)
            role = str(account["role"])
            is_staff = bool(account["is_staff"])
            user, _ = User.objects.update_or_create(
                username=username,
                defaults={
                    "role": role,
                    "is_active": True,
                    "is_staff": is_staff,
                    "is_superuser": False,
                    "is_demo": True,
                },
            )
            user.set_password(str(account["password"]))
            user.save(update_fields=["password"])
            users[str(account["key"])] = user

        return users

    def _ensure_username_is_available(self, username: str) -> None:
        matches = list(User.objects.filter(username__iexact=username).order_by("id"))
        non_demo_user = next((user for user in matches if not user.is_demo), None)
        if non_demo_user is not None:
            raise CommandError(
                f"Demo username '{username}' belongs to a non-demo user. "
                "Choose a different EVAL_*_USERNAME; the existing account was not changed."
            )

        case_variant = next(
            (user for user in matches if user.username != username),
            None,
        )
        if case_variant is not None:
            raise CommandError(
                f"Demo username '{username}' differs only by case from an existing "
                "demo account. Use the same EVAL_*_USERNAME value to avoid duplicates."
            )

    def _seed_shuttle(self) -> None:
        Shuttle.objects.get_or_create(
            identifier="SHUTTLE-01",
            defaults={
                "status": Shuttle.ShuttleStatus.IDLE,
                "battery_percentage": 87,
            },
        )

    def _seed_sample_pallets(self, demo_admin: User) -> bool:
        if Pallet.objects.count() != 0:
            return False

        codes = [sample[0] for sample in SAMPLE_PALLETS]
        locations = {
            location.code: location
            for location in StorageLocation.objects.select_for_update(of=("self",)).filter(
                code__in=codes,
                location_type=StorageLocation.LocationType.STORAGE,
                pallet__isnull=True,
            )
        }
        missing_codes = [code for code in codes if code not in locations]
        if missing_codes:
            raise CommandError(
                "Cannot seed sample pallets; storage locations are unavailable: "
                + ", ".join(missing_codes)
            )

        Pallet.objects.bulk_create(
            [
                Pallet(
                    location=locations[location_code],
                    pallet_number=pallet_number,
                    barcode=barcode,
                    item_name=item_name,
                    quantity=quantity,
                    loaded_by=demo_admin,
                )
                for (
                    location_code,
                    pallet_number,
                    barcode,
                    item_name,
                    quantity,
                ) in SAMPLE_PALLETS
            ]
        )
        return True

    def _seed_history(self) -> None:
        today = datetime.now(timezone.utc).date()
        for days_ago, occupied_count in zip(
            range(6, 0, -1), HISTORICAL_OCCUPANCY, strict=True
        ):
            snapshot_date = today - timedelta(days=days_ago)
            OccupancyHistory.objects.get_or_create(
                date=snapshot_date,
                defaults={
                    "occupied_count": occupied_count,
                    "free_count": 24 - occupied_count,
                },
            )
