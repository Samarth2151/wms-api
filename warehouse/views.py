"""Authentication and admin-only user management endpoints."""

from datetime import timedelta

from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .exceptions import api_error_payload
from .models import OccupancyHistory, Pallet, Shuttle, StorageLocation, User
from .permissions import IsAdmin, IsAdminOrAuditor, IsAdminOrTechnician
from .serializers import (
    LoadPalletInputSerializer,
    OccupancyHistorySerializer,
    PalletSerializer,
    ShuttleSerializer,
    StorageLocationSerializer,
    UnloadPalletInputSerializer,
    UserCreateSerializer,
    UserListSerializer,
    UserProfileSerializer,
    UserUpdateSerializer,
    WarehouseTokenObtainPairSerializer,
)
from .services import (
    TOTAL_STORAGE_LOCATIONS,
    WarehouseOperationError,
    get_warehouse_summary,
    load_pallet,
    sync_today_occupancy,
    unload_pallet,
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


def _warehouse_error_response(error: WarehouseOperationError) -> Response:
    return Response(
        api_error_payload(
            code=error.code,
            message=error.message,
            fields=error.fields,
        ),
        status=error.status_code,
    )


class WarehouseView(APIView):
    """Return all warehouse locations and a compact occupancy summary."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        locations = StorageLocation.objects.select_related(
            "pallet",
            "pallet__loaded_by",
        ).order_by("row", "column")
        return Response(
            {
                "summary": get_warehouse_summary(),
                "locations": StorageLocationSerializer(locations, many=True).data,
            }
        )


class LoadPalletView(APIView):
    """Validate and load a pallet into an available storage slot."""

    permission_classes = [IsAuthenticated, IsAdminOrTechnician]

    def post(self, request):
        serializer = LoadPalletInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            pallet = load_pallet(
                destination_code=serializer.validated_data["destination"],
                pallet_number=serializer.validated_data["pallet_number"],
                barcode=serializer.validated_data["barcode"],
                item_name=serializer.validated_data["item_name"],
                quantity=serializer.validated_data["quantity"],
                user=request.user,
            )
        except WarehouseOperationError as error:
            return _warehouse_error_response(error)

        return Response(
            {
                "pallet": PalletSerializer(pallet).data,
                "summary": get_warehouse_summary(),
            },
            status=status.HTTP_201_CREATED,
        )


class UnloadPalletView(APIView):
    """Remove a pallet from its storage slot and report the released capacity."""

    permission_classes = [IsAuthenticated, IsAdminOrTechnician]

    def post(self, request):
        serializer = UnloadPalletInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            unloaded = unload_pallet(
                location_code=serializer.validated_data["location"]
            )
        except WarehouseOperationError as error:
            return _warehouse_error_response(error)

        return Response(
            {
                "message": "Pallet unloaded and storage location freed.",
                "unloaded": unloaded,
                "summary": get_warehouse_summary(),
            }
        )


class ShuttleView(APIView):
    """Return the first registered shuttle for all authenticated roles."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        shuttle = Shuttle.objects.first()
        if shuttle is None:
            raise NotFound("No shuttle has been registered.")
        return Response(ShuttleSerializer(shuttle).data)


class AuditorDashboardView(APIView):
    """Return live occupancy, recent snapshots, and current pallet inventory."""

    permission_classes = [IsAuthenticated, IsAdminOrAuditor]

    def get(self, request):
        today = sync_today_occupancy()
        start_date = today.date - timedelta(days=6)
        history = OccupancyHistory.objects.filter(
            date__gte=start_date,
            date__lte=today.date,
        ).order_by("date")
        pallets = Pallet.objects.select_related(
            "location",
            "loaded_by",
        ).order_by("location__row", "location__column")
        summary = get_warehouse_summary()
        utilization_percent = round(
            summary["occupied_count"] / TOTAL_STORAGE_LOCATIONS * 100,
            1,
        )

        return Response(
            {
                "summary": {
                    **summary,
                    "utilization_percent": utilization_percent,
                },
                "history": OccupancyHistorySerializer(history, many=True).data,
                "pallets": PalletSerializer(pallets, many=True).data,
            }
        )
