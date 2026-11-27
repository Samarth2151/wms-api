"""Focused serializers for authentication and user administration."""

from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import OccupancyHistory, Pallet, Shuttle, StorageLocation, User


class UserProfileSerializer(serializers.ModelSerializer):
    """Safe user fields returned by authentication endpoints."""

    class Meta:
        model = User
        fields = ("id", "username", "role", "is_active")
        read_only_fields = fields


class WarehouseTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Add a safe user profile to the standard access and refresh tokens."""

    def validate(self, attrs):
        data = super().validate(attrs)
        data["user"] = UserProfileSerializer(self.user).data
        return data


class UserListSerializer(serializers.ModelSerializer):
    """User fields that are safe to show in the admin user list."""

    class Meta:
        model = User
        fields = ("id", "username", "role", "is_active", "date_joined")
        read_only_fields = fields


class UserCreateSerializer(serializers.ModelSerializer):
    """Validate and safely create a warehouse user account."""

    role = serializers.ChoiceField(choices=User.Role.choices, required=True)
    password = serializers.CharField(
        write_only=True,
        min_length=8,
        trim_whitespace=False,
    )

    class Meta:
        model = User
        fields = ("id", "username", "password", "role", "is_active", "date_joined")
        read_only_fields = ("id", "is_active", "date_joined")

    def validate_username(self, value: str) -> str:
        username = value.strip()
        if User.objects.filter(username__iexact=username).exists():
            raise serializers.ValidationError(
                "A user with this username already exists."
            )
        return username

    def create(self, validated_data):
        password = validated_data.pop("password")
        return User.objects.create_user(password=password, **validated_data)


class UserUpdateSerializer(serializers.ModelSerializer):
    """Allow role, active-state, and password updates without exposing hashes."""

    password = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=False,
        min_length=8,
        trim_whitespace=False,
    )

    class Meta:
        model = User
        fields = ("role", "is_active", "password")

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError(
                "Provide at least one of role, is_active, or password."
            )
        return attrs

    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)
        if password is not None:
            instance.set_password(password)
        return super().update(instance, validated_data)


class PalletSerializer(serializers.ModelSerializer):
    """Safe pallet details including warehouse and loader labels."""

    location_code = serializers.CharField(source="location.code", read_only=True)
    loaded_by_username = serializers.CharField(
        source="loaded_by.username",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = Pallet
        fields = (
            "id",
            "pallet_number",
            "barcode",
            "item_name",
            "quantity",
            "location_code",
            "loaded_at",
            "loaded_by_username",
        )
        read_only_fields = fields


class StorageLocationSerializer(serializers.ModelSerializer):
    """Location state with its active pallet, when the slot is occupied."""

    status = serializers.SerializerMethodField()
    pallet = PalletSerializer(read_only=True)

    class Meta:
        model = StorageLocation
        fields = ("code", "column", "row", "location_type", "status", "pallet")
        read_only_fields = fields

    def get_status(self, location: StorageLocation) -> str:
        if location.location_type == StorageLocation.LocationType.TRANSFER:
            return "TRANSFER"
        return "OCCUPIED" if getattr(location, "pallet", None) else "FREE"


class LoadPalletInputSerializer(serializers.Serializer):
    """Validate the client fields required to load a pallet."""

    destination = serializers.CharField(max_length=2, allow_blank=False)
    pallet_number = serializers.CharField(max_length=64, allow_blank=False)
    barcode = serializers.CharField(max_length=64, allow_blank=False)
    item_name = serializers.CharField(max_length=128, allow_blank=False)
    quantity = serializers.IntegerField(min_value=1)


class UnloadPalletInputSerializer(serializers.Serializer):
    """Validate the location code used to unload a pallet."""

    location = serializers.CharField(max_length=2, allow_blank=False)


class ShuttleSerializer(serializers.ModelSerializer):
    """Shuttle state and battery telemetry."""

    class Meta:
        model = Shuttle
        fields = ("identifier", "status", "battery_percentage", "updated_at")
        read_only_fields = fields


class OccupancyHistorySerializer(serializers.ModelSerializer):
    """Daily occupancy values for the auditor dashboard chart."""

    class Meta:
        model = OccupancyHistory
        fields = ("date", "occupied_count", "free_count")
        read_only_fields = fields
