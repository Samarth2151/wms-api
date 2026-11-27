"""Top-level URL routes for the warehouse API."""

from django.urls import include, path
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response


@api_view(["GET"])
@permission_classes([AllowAny])
def health_check(_request):
    """Return an unauthenticated service readiness response."""
    return Response({"status": "ok", "service": "wms-api"})


urlpatterns = [
    path("", health_check, name="root"),
    path("health/", health_check, name="health"),
    path("api/", include("warehouse.urls")),
]
