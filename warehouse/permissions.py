"""Explicit role permissions for warehouse API endpoints."""

from rest_framework.permissions import BasePermission

from .models import User


class ActiveWarehouseUserPermission(BasePermission):
    """Shared authentication and active-account checks for role permissions."""

    allowed_roles: frozenset[str] = frozenset()

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.role in self.allowed_roles
        )


class IsAdmin(ActiveWarehouseUserPermission):
    """Allow only active administrator accounts."""

    allowed_roles = frozenset({User.Role.ADMIN})


class IsAdminOrTechnician(ActiveWarehouseUserPermission):
    """Allow active administrators and technicians."""

    allowed_roles = frozenset({User.Role.ADMIN, User.Role.TECHNICIAN})


class IsAdminOrAuditor(ActiveWarehouseUserPermission):
    """Allow active administrators and auditors."""

    allowed_roles = frozenset({User.Role.ADMIN, User.Role.AUDITOR})
