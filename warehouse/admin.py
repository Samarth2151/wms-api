"""Django admin configuration for local warehouse inspection."""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import OccupancyHistory, Pallet, Shuttle, StorageLocation, User


@admin.register(User)
class WarehouseUserAdmin(UserAdmin):
    list_display = (*UserAdmin.list_display, "role")
    list_filter = (*UserAdmin.list_filter, "role")
    fieldsets = UserAdmin.fieldsets + (
        ("Warehouse access", {"fields": ("role",)}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("Warehouse access", {"fields": ("role",)}),
    )


@admin.register(StorageLocation)
class StorageLocationAdmin(admin.ModelAdmin):
    list_display = ("code", "column", "row", "location_type")
    list_filter = ("location_type", "column")
    search_fields = ("code",)
    ordering = ("row", "column")


@admin.register(Pallet)
class PalletAdmin(admin.ModelAdmin):
    list_display = (
        "pallet_number",
        "item_name",
        "quantity",
        "location",
        "loaded_at",
        "loaded_by",
    )
    list_filter = ("loaded_at",)
    search_fields = ("pallet_number", "barcode", "item_name", "location__code")


@admin.register(Shuttle)
class ShuttleAdmin(admin.ModelAdmin):
    list_display = ("identifier", "status", "battery_percentage", "updated_at")
    list_filter = ("status",)
    search_fields = ("identifier",)


@admin.register(OccupancyHistory)
class OccupancyHistoryAdmin(admin.ModelAdmin):
    list_display = ("date", "occupied_count", "free_count")
    date_hierarchy = "date"
    ordering = ("date",)
