"""URL routes for warehouse API endpoints."""

from django.urls import path

from .views import (
    CurrentUserView,
    LoginView,
    RefreshView,
    UserDetailView,
    UserListCreateView,
)


urlpatterns = [
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/refresh/", RefreshView.as_view(), name="auth-refresh"),
    path("auth/me/", CurrentUserView.as_view(), name="auth-me"),
    path("users/", UserListCreateView.as_view(), name="user-list"),
    path("users/<int:pk>/", UserDetailView.as_view(), name="user-detail"),
]
