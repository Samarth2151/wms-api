"""Focused serializers for authentication and user administration."""

from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import User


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
