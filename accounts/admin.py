from django.contrib import admin
from .models import AdminProfile, Voter


@admin.register(Voter)
class VoterAdmin(admin.ModelAdmin):
    list_display = ('voter_id', 'full_name', 'location', 'has_voted', 'is_blocked', 'registered_via', 'created_at')
    list_filter = ('has_voted', 'is_blocked', 'registered_via', 'location')
    search_fields = ('voter_id', 'full_name', 'phone')
    readonly_fields = ('pin_hash', 'voted_at', 'created_at')


@admin.register(AdminProfile)
class AdminProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'totp_enabled')
