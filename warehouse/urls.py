"""URL routes for warehouse API endpoints."""

from django.urls import path

from .views import (
    CurrentUserView,
    AuditorDashboardView,
    LoadPalletView,
    LoginView,
    RefreshView,
    ShuttleView,
    UnloadPalletView,
    UserDetailView,
    UserListCreateView,
    WarehouseView,
)


urlpatterns = [
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/refresh/", RefreshView.as_view(), name="auth-refresh"),
    path("auth/me/", CurrentUserView.as_view(), name="auth-me"),
    path("users/", UserListCreateView.as_view(), name="user-list"),
    path("users/<int:pk>/", UserDetailView.as_view(), name="user-detail"),
    path("warehouse/", WarehouseView.as_view(), name="warehouse"),
    path("warehouse/load/", LoadPalletView.as_view(), name="warehouse-load"),
    path("warehouse/unload/", UnloadPalletView.as_view(), name="warehouse-unload"),
    path("shuttle/", ShuttleView.as_view(), name="shuttle"),
    path("auditor/dashboard/", AuditorDashboardView.as_view(), name="auditor-dashboard"),
]
