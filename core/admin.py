from django.contrib import admin
from .models import AuditLog, BackupLog, Location, Notification


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ('name', 'region', 'status', 'latitude', 'longitude', 'created_at')
    list_filter = ('status', 'region')
    search_fields = ('name', 'region')


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'actor', 'action', 'ip')
    list_filter = ('action',)
    search_fields = ('action', 'actor__username', 'ip')
    readonly_fields = ('actor', 'action', 'details', 'ip', 'created_at')

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'type', 'title', 'is_read')
    list_filter = ('type', 'is_read')


@admin.register(BackupLog)
class BackupLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'file', 'size')
