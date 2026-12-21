from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import models
from core.models import Location


class Voter(models.Model):
    """Registered voter linked 1-to-1 with Django Auth User."""

    class RegisteredVia(models.TextChoices):
        ADMIN = 'ADMIN', 'Admin'
        SELF = 'SELF', 'Self'

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='voter_profile',
    )
    voter_id = models.CharField(max_length=20, unique=True, db_index=True)
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=30, unique=True, null=True, blank=True)
    pin_hash = models.CharField(max_length=255)
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='voters')
    is_blocked = models.BooleanField(default=False)
    has_voted = models.BooleanField(default=False, db_index=True)
    voted_at = models.DateTimeField(null=True, blank=True)
    registered_via = models.CharField(
        max_length=10,
        choices=RegisteredVia.choices,
        default=RegisteredVia.ADMIN,
    )
    failed_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['voter_id']
        indexes = [
            models.Index(fields=['has_voted']),
            models.Index(fields=['is_blocked']),
            models.Index(fields=['location', 'has_voted']),
        ]

    def __str__(self):
        return f"{self.voter_id} - {self.full_name}"

    def set_pin(self, raw_pin: str):
        self.pin_hash = make_password(raw_pin)

    def check_pin(self, raw_pin: str) -> bool:
        return check_password(raw_pin, self.pin_hash)

    @property
    def status_label(self) -> str:
        if self.is_blocked:
            return 'Block'
        if self.has_voted:
            return 'Wuu codeeyay'
        return 'Sugaya'


class AdminProfile(models.Model):
    """Optional TOTP 2FA configuration for admin/observer accounts."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='admin_profile',
    )
    totp_secret = models.CharField(max_length=64, blank=True, default='')
    totp_enabled = models.BooleanField(default=False)

    def __str__(self):
        return f"AdminProfile({self.user.username}, 2FA={self.totp_enabled})"
