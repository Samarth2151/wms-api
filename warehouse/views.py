"""Authentication and admin-only user management endpoints."""

from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .models import User
from .permissions import IsAdmin
from .serializers import (
    UserCreateSerializer,
    UserListSerializer,
    UserProfileSerializer,
    UserUpdateSerializer,
    WarehouseTokenObtainPairSerializer,
)


class LoginView(TokenObtainPairView):
    """Issue JWT tokens and include the authenticated user's safe profile."""

    permission_classes = [AllowAny]
    serializer_class = WarehouseTokenObtainPairSerializer


class RefreshView(TokenRefreshView):
    """Exchange a valid refresh token for a new access token."""

    permission_classes = [AllowAny]


class CurrentUserView(APIView):
    """Return the profile associated with the current bearer token."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserProfileSerializer(request.user).data)


class UserListCreateView(generics.ListCreateAPIView):
    """List or create accounts; both operations require an active admin."""

    queryset = User.objects.all().order_by("id")
    permission_classes = [IsAuthenticated, IsAdmin]

    def get_serializer_class(self):
        if self.request.method == "POST":
            return UserCreateSerializer
        return UserListSerializer


class UserDetailView(APIView):
    """Patch or delete one user, with protections against self lockout."""

    permission_classes = [IsAuthenticated, IsAdmin]

    def patch(self, request, pk: int):
        target = get_object_or_404(User, pk=pk)
        serializer = UserUpdateSerializer(target, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)

        if target.pk == request.user.pk:
            changes = serializer.validated_data
            if changes.get("role") not in (None, User.Role.ADMIN):
                raise ValidationError(
                    {"role": "You cannot demote your own administrator account."}
                )
            if changes.get("is_active") is False:
                raise ValidationError(
                    {"is_active": "You cannot deactivate your own account."}
                )

        updated_user = serializer.save()
        return Response(UserListSerializer(updated_user).data)

    def delete(self, request, pk: int):
        target = get_object_or_404(User, pk=pk)
        if target.pk == request.user.pk:
            raise ValidationError(
                {"detail": "You cannot delete your own administrator account."}
            )

        target.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
