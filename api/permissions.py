from rest_framework.permissions import BasePermission, SAFE_METHODS
from accounts.services import can_edit_dashboard, is_dashboard_user


class IsDashboardViewer(BasePermission):
    """Allow Super Admin, Admin, or Observer."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and is_dashboard_user(request.user))


class IsDashboardEditor(BasePermission):
    """Allow Super Admin or Admin on write operations; Observer is read-only."""

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated and is_dashboard_user(request.user)):
            return False
        if request.method in SAFE_METHODS:
            return True
        return can_edit_dashboard(request.user)


class IsAuthenticatedVoter(BasePermission):
    """Allow authenticated voter accounts."""

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and hasattr(request.user, 'voter_profile')
        )
