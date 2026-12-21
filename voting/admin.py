from django.contrib import admin
from .models import Candidate, ElectionSetting, Vote


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'party', 'position', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('full_name', 'party')


@admin.register(Vote)
class VoteAdmin(admin.ModelAdmin):
    list_display = ('id', 'candidate', 'location', 'cast_at')
    list_filter = ('location', 'candidate')
    readonly_fields = ('candidate', 'location', 'cast_at', 'ip_hash', 'device_hash')


@admin.register(ElectionSetting)
class ElectionSettingAdmin(admin.ModelAdmin):
    list_display = ('name', 'state', 'start_at', 'end_at', 'allow_self_registration', 'show_public_results')
