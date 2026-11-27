"""Transactional warehouse operations and small domain summaries."""

from datetime import timezone as datetime_timezone
from typing import TypedDict

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import OccupancyHistory, Pallet, StorageLocation, User


TOTAL_STORAGE_LOCATIONS = 24


class WarehouseOperationError(Exception):
    """A domain failure that the API layer can map to an HTTP response."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        fields: dict[str, list[str]] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.fields = fields or {}


class UnloadedPallet(TypedDict):
    id: int
    pallet_number: str
    barcode: str
    item_name: str
    quantity: int
    location_code: str
    loaded_by_username: str | None


class UnloadSummary(TypedDict):
    pallet: UnloadedPallet
    freed_location: str


def _trim_required(value: str, field: str) -> str:
    cleaned = value.strip() if isinstance(value, str) else ""
    if not cleaned:
        raise WarehouseOperationError(
            status_code=400,
            code="invalid_input",
            message=f"{field} must not be empty.",
            fields={field: ["This field is required."]},
        )
    return cleaned


def get_warehouse_summary() -> dict[str, int]:
    """Return current storage capacity and occupancy counts."""
    occupied_count = StorageLocation.objects.filter(
        location_type=StorageLocation.LocationType.STORAGE,
        pallet__isnull=False,
    ).count()
    return {
        "total_storage": TOTAL_STORAGE_LOCATIONS,
        "occupied_count": occupied_count,
        "free_count": TOTAL_STORAGE_LOCATIONS - occupied_count,
    }


def sync_today_occupancy() -> OccupancyHistory:
    """Upsert today's UTC occupancy snapshot from the live warehouse state."""
    today = timezone.now().astimezone(datetime_timezone.utc).date()
    occupied_count = StorageLocation.objects.filter(
        location_type=StorageLocation.LocationType.STORAGE,
        pallet__isnull=False,
    ).count()
    return OccupancyHistory.objects.update_or_create(
        date=today,
        defaults={
            "occupied_count": occupied_count,
            "free_count": TOTAL_STORAGE_LOCATIONS - occupied_count,
        },
    )[0]


def load_pallet(
    *,
    destination_code: str,
    pallet_number: str,
    barcode: str,
    item_name: str,
    quantity: int,
    user: User,
) -> Pallet:
    """Place a new pallet in a free storage location atomically."""
    destination_code = _trim_required(destination_code, "destination").upper()
    pallet_number = _trim_required(pallet_number, "pallet_number")
    barcode = _trim_required(barcode, "barcode")
    item_name = _trim_required(item_name, "item_name")

    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
        raise WarehouseOperationError(
            status_code=400,
            code="invalid_input",
            message="Quantity must be an integer greater than or equal to 1.",
            fields={"quantity": ["Enter a whole number greater than or equal to 1."]},
        )

    try:
        with transaction.atomic():
            try:
                location = StorageLocation.objects.select_for_update().get(
                    code=destination_code
                )
            except StorageLocation.DoesNotExist as exc:
                raise WarehouseOperationError(
                    status_code=404,
                    code="location_not_found",
                    message=f"Storage location {destination_code} does not exist.",
                    fields={"destination": ["Choose a valid warehouse location."]},
                ) from exc

            if location.location_type == StorageLocation.LocationType.TRANSFER:
                raise WarehouseOperationError(
                    status_code=400,
                    code="invalid_destination",
                    message="Pallets cannot be stored at the A1 transfer point.",
                    fields={"destination": ["Choose a storage location, not A1."]},
                )

            if Pallet.objects.filter(location=location).exists():
                raise WarehouseOperationError(
                    status_code=409,
                    code="location_occupied",
                    message=f"Storage location {destination_code} is already occupied.",
                    fields={"destination": ["Choose a free storage location."]},
                )

            _ensure_unique_pallet_value("pallet_number", pallet_number)
            _ensure_unique_pallet_value("barcode", barcode)

            pallet = Pallet(
                location=location,
                pallet_number=pallet_number,
                barcode=barcode,
                item_name=item_name,
                quantity=quantity,
                loaded_by=user,
            )
            try:
                pallet.full_clean()
            except DjangoValidationError as exc:
                fields = _validation_error_fields(exc)
                if "pallet_number" in fields or "barcode" in fields:
                    field = "pallet_number" if "pallet_number" in fields else "barcode"
                    raise WarehouseOperationError(
                        status_code=409,
                        code=f"duplicate_{field}",
                        message=f"A pallet with this {field.replace('_', ' ')} already exists.",
                        fields=fields,
                    ) from exc
                raise WarehouseOperationError(
                    status_code=400,
                    code="invalid_pallet",
                    message="Pallet details are invalid.",
                    fields=fields,
                ) from exc

            pallet.save(force_insert=True)
            sync_today_occupancy()
            return pallet
    except IntegrityError as exc:
        # The database remains the final arbiter if concurrent requests pass
        # the preflight checks at the same time.
        if Pallet.objects.filter(pallet_number=pallet_number).exists():
            _raise_duplicate("pallet_number")
        if Pallet.objects.filter(barcode=barcode).exists():
            _raise_duplicate("barcode")
        if Pallet.objects.filter(location__code=destination_code).exists():
            raise WarehouseOperationError(
                status_code=409,
                code="location_occupied",
                message=f"Storage location {destination_code} is already occupied.",
                fields={"destination": ["Choose a free storage location."]},
            ) from exc
        raise WarehouseOperationError(
            status_code=409,
            code="warehouse_conflict",
            message="The warehouse changed while the pallet was being loaded. Try again.",
        ) from exc


def unload_pallet(*, location_code: str) -> UnloadSummary:
    """Remove the active pallet from a storage location atomically."""
    location_code = _trim_required(location_code, "location").upper()

    with transaction.atomic():
        try:
            location = StorageLocation.objects.select_for_update().get(
                code=location_code
            )
        except StorageLocation.DoesNotExist as exc:
            raise WarehouseOperationError(
                status_code=404,
                code="location_not_found",
                message=f"Storage location {location_code} does not exist.",
                fields={"location": ["Choose a valid warehouse location."]},
            ) from exc

        if location.location_type == StorageLocation.LocationType.TRANSFER:
            raise WarehouseOperationError(
                status_code=400,
                code="invalid_location",
                message="The A1 transfer point cannot be unloaded as a storage slot.",
                fields={"location": ["Choose a storage location, not A1."]},
            )

        pallet = Pallet.objects.select_for_update().filter(location=location).first()
        if pallet is None:
            raise WarehouseOperationError(
                status_code=400,
                code="location_empty",
                message=f"Storage location {location_code} is already empty.",
                fields={"location": ["Choose an occupied storage location."]},
            )

        summary: UnloadSummary = {
            "pallet": {
                "id": pallet.id,
                "pallet_number": pallet.pallet_number,
                "barcode": pallet.barcode,
                "item_name": pallet.item_name,
                "quantity": pallet.quantity,
                "location_code": location.code,
                "loaded_by_username": (
                    pallet.loaded_by.username if pallet.loaded_by_id else None
                ),
            },
            "freed_location": location.code,
        }
        pallet.delete()
        sync_today_occupancy()
        return summary


def _ensure_unique_pallet_value(field: str, value: str) -> None:
    if Pallet.objects.filter(**{field: value}).exists():
        _raise_duplicate(field)


def _raise_duplicate(field: str) -> None:
    raise WarehouseOperationError(
        status_code=409,
        code=f"duplicate_{field}",
        message=f"A pallet with this {field.replace('_', ' ')} already exists.",
        fields={field: ["This value is already in use."]},
    )


def _validation_error_fields(exc: DjangoValidationError) -> dict[str, list[str]]:
    if hasattr(exc, "message_dict"):
        return {
            field: [str(message) for message in messages]
            for field, messages in exc.message_dict.items()
        }
    return {"non_field_errors": [str(message) for message in exc.messages]}
