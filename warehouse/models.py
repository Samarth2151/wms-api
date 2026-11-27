"""Normalized warehouse entities and their database-enforced invariants."""

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Cast, Concat


class User(AbstractUser):
    """Application user with a warehouse role."""

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        AUDITOR = "AUDITOR", "Auditor"
        TECHNICIAN = "TECHNICIAN", "Technician"

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.AUDITOR)
    is_demo = models.BooleanField(default=False, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=Q(role__in=["ADMIN", "AUDITOR", "TECHNICIAN"]),
                name="user_role_valid",
            ),
        ]


class StorageLocation(models.Model):
    """One of the 25 cells on the warehouse floor plan."""

    class LocationType(models.TextChoices):
        TRANSFER = "TRANSFER", "Transfer point"
        STORAGE = "STORAGE", "Storage slot"

    code = models.CharField(max_length=2, unique=True)
    column = models.CharField(max_length=1)
    row = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    location_type = models.CharField(max_length=16, choices=LocationType.choices)

    class Meta:
        ordering = ["row", "column"]
        constraints = [
            models.UniqueConstraint(
                fields=["column", "row"],
                name="uniq_location_column_row",
            ),
            models.CheckConstraint(
                check=Q(column__in=["A", "B", "C", "D", "E"]),
                name="loc_column_in_floor",
            ),
            models.CheckConstraint(
                check=Q(row__gte=1) & Q(row__lte=5),
                name="loc_row_in_floor",
            ),
            models.CheckConstraint(
                check=Q(
                    code=Concat(
                        F("column"),
                        Cast(F("row"), output_field=models.CharField()),
                    )
                ),
                name="loc_code_matches_coords",
            ),
            models.CheckConstraint(
                check=(
                    Q(column="A", row=1, location_type="TRANSFER")
                    | (
                        (~Q(column="A", row=1))
                        & Q(location_type="STORAGE")
                    )
                ),
                name="loc_a1_transfer_only",
            ),
        ]

    def clean(self) -> None:
        """Keep the location code and type aligned with its floor coordinates."""
        super().clean()
        errors = {}

        if self.column not in {"A", "B", "C", "D", "E"}:
            errors["column"] = "Column must be between A and E."
        if self.row is not None and not 1 <= self.row <= 5:
            errors["row"] = "Row must be between 1 and 5."
        if self.column and self.row is not None and self.code != f"{self.column}{self.row}":
            errors["code"] = "Code must match the column and row."

        expected_type = (
            self.LocationType.TRANSFER
            if self.column == "A" and self.row == 1
            else self.LocationType.STORAGE
        )
        if self.location_type != expected_type:
            errors["location_type"] = (
                "A1 must be the transfer point; all other floor cells are storage."
            )

        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return self.code


class Pallet(models.Model):
    """Active stock currently assigned to one storage location."""

    location = models.OneToOneField(
        StorageLocation,
        on_delete=models.PROTECT,
        related_name="pallet",
    )
    pallet_number = models.CharField(max_length=64, unique=True)
    barcode = models.CharField(max_length=64, unique=True)
    item_name = models.CharField(max_length=128)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    loaded_at = models.DateTimeField(auto_now_add=True)
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="loaded_pallets",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=Q(quantity__gte=1),
                name="pallet_quantity_positive",
            ),
        ]

    def clean(self) -> None:
        """Prevent active stock from being assigned to the A1 transfer point."""
        super().clean()
        if (
            self.location_id
            and self.location.location_type != StorageLocation.LocationType.STORAGE
        ):
            raise ValidationError(
                {"location": "Pallets can only be stored in storage locations."}
            )

    def __str__(self) -> str:
        return self.pallet_number


class Shuttle(models.Model):
    """Warehouse shuttle status and battery telemetry."""

    class ShuttleStatus(models.TextChoices):
        IDLE = "IDLE", "Idle"
        ACTIVE = "ACTIVE", "Active"
        CHARGING = "CHARGING", "Charging"
        MAINTENANCE = "MAINTENANCE", "Maintenance"

    identifier = models.CharField(max_length=32, unique=True)
    status = models.CharField(
        max_length=20,
        choices=ShuttleStatus.choices,
        default=ShuttleStatus.IDLE,
    )
    battery_percentage = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=Q(status__in=["IDLE", "ACTIVE", "CHARGING", "MAINTENANCE"]),
                name="shuttle_status_valid",
            ),
            models.CheckConstraint(
                check=Q(battery_percentage__gte=0)
                & Q(battery_percentage__lte=100),
                name="shuttle_battery_in_range",
            ),
        ]
        ordering = ["identifier"]

    def __str__(self) -> str:
        return self.identifier


class OccupancyHistory(models.Model):
    """Daily snapshot of occupied and free storage slots."""

    date = models.DateField(unique=True)
    occupied_count = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(24)]
    )
    free_count = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(24)]
    )

    class Meta:
        ordering = ["date"]
        constraints = [
            models.CheckConstraint(
                check=Q(occupied_count__gte=0) & Q(occupied_count__lte=24),
                name="occupancy_occupied_range",
            ),
            models.CheckConstraint(
                check=Q(free_count__gte=0) & Q(free_count__lte=24),
                name="occupancy_free_range",
            ),
            models.CheckConstraint(
                check=Q(occupied_count=24 - F("free_count")),
                name="occupancy_counts_total_24",
            ),
        ]

    def clean(self) -> None:
        """Require each daily snapshot to account for every storage slot."""
        super().clean()
        if (
            self.occupied_count is not None
            and self.free_count is not None
            and self.occupied_count + self.free_count != 24
        ):
            raise ValidationError(
                "Occupied and free counts must add up to 24 storage slots."
            )
