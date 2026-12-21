from rest_framework import serializers
from accounts.models import Voter
from core.models import AuditLog, BackupLog, Location, Notification
from voting.models import Candidate, ElectionSetting


class LocationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Location
        fields = ['id', 'name', 'region', 'latitude', 'longitude', 'status', 'created_at']


class CandidateSerializer(serializers.ModelSerializer):
    photo_url = serializers.SerializerMethodField()
    initials = serializers.ReadOnlyField()
    votes_count = serializers.IntegerField(source='votes.count', read_only=True)

    class Meta:
        model = Candidate
        fields = [
            'id', 'full_name', 'party', 'bio', 'photo_url',
            'initials', 'color', 'position', 'is_active', 'votes_count', 'created_at',
        ]

    def get_photo_url(self, obj):
        return obj.photo.url if obj.photo else None


class VoterAdminSerializer(serializers.ModelSerializer):
    location_name = serializers.CharField(source='location.name', read_only=True)
    location_status = serializers.CharField(source='location.status', read_only=True)
    status_label = serializers.ReadOnlyField()

    class Meta:
        model = Voter
        # Strictly NO candidate or Vote reference ever exposed here
        fields = [
            'id', 'voter_id', 'full_name', 'phone', 'location', 'location_name',
            'location_status', 'is_blocked', 'has_voted', 'voted_at',
            'registered_via', 'status_label', 'created_at',
        ]


class ElectionSettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = ElectionSetting
        fields = [
            'name', 'start_at', 'end_at', 'state',
            'allow_self_registration', 'show_public_results', 'updated_at',
        ]


class AuditLogSerializer(serializers.ModelSerializer):
    actor_username = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = ['id', 'actor_username', 'action', 'details', 'ip', 'created_at']

    def get_actor_username(self, obj):
        return obj.actor.username if obj.actor else 'System'


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ['id', 'title', 'body', 'type', 'is_read', 'created_at']


class BackupLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = BackupLog
        fields = ['id', 'file', 'size', 'created_at']
