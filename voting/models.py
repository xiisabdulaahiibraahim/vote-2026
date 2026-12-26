import base64
import io
import os
from datetime import timedelta
from PIL import Image, ImageOps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import models
from django.utils import timezone

from core.models import Location

ALLOWED_IMAGE_FORMATS = {'JPEG', 'PNG', 'WEBP'}
ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}


def validate_and_resize_candidate_photo(uploaded_file):
    """Validate file size (<=3MB) and format (JPG/PNG/WebP), returning a 400x400 square ContentFile."""
    if uploaded_file.size > getattr(settings, 'MAX_CANDIDATE_IMAGE_SIZE', 3 * 1024 * 1024):
        raise ValidationError('Cabbirka sawirka waa inuusan ka badnaan 3MB.')

    ext = os.path.splitext(uploaded_file.name or '')[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError('Fadlan geli sawir JPG, PNG, ama WebP ah oo keliya.')

    try:
        uploaded_file.seek(0)
        img = Image.open(uploaded_file)
        img.verify()
        uploaded_file.seek(0)
        img = Image.open(uploaded_file)
    except Exception:
        raise ValidationError('Faylka sawirku ma aha mid sax ah.')

    if (img.format or '').upper() not in ALLOWED_IMAGE_FORMATS:
        raise ValidationError('Nooca sawirka waa inuu noqdaa JPG, PNG, ama WebP.')

    img = ImageOps.exif_transpose(img)
    if img.mode in ('RGBA', 'P') and ext in ('.jpg', '.jpeg'):
        img = img.convert('RGB')
    elif img.mode not in ('RGB', 'RGBA'):
        img = img.convert('RGB')

    resized = ImageOps.fit(img, (400, 400), method=Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    if ext == '.png':
        out_format, out_ext = 'PNG', '.png'
    elif ext == '.webp':
        out_format, out_ext = 'WEBP', '.webp'
    else:
        if resized.mode != 'RGB':
            resized = resized.convert('RGB')
        out_format, out_ext = 'JPEG', '.jpg'

    resized.save(buffer, format=out_format, quality=90)
    buffer.seek(0)
    base_name = os.path.splitext(os.path.basename(uploaded_file.name or 'candidate'))[0]
    return ContentFile(buffer.read(), name=f'{base_name}_400x400{out_ext}')


def file_to_data_url(content_file) -> str:
    """Encode a resized ContentFile as a Base64 data URL for DB persistence (Vercel-safe)."""
    content_file.seek(0)
    raw = content_file.read()
    ext = os.path.splitext(content_file.name or '')[1].lower()
    mime = {
        '.png': 'image/png',
        '.webp': 'image/webp',
    }.get(ext, 'image/jpeg')
    b64 = base64.b64encode(raw).decode('ascii')
    return f'data:{mime};base64,{b64}'


class Candidate(models.Model):
    """Election candidate."""

    full_name = models.CharField(max_length=150)
    party = models.CharField(max_length=150)
    bio = models.TextField(blank=True)
    photo = models.ImageField(upload_to='candidates/', null=True, blank=True)
    photo_data = models.TextField(blank=True, default='')
    color = models.CharField(max_length=20, default='#2563EB')
    position = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['position', 'full_name']

    def __str__(self):
        return f"{self.full_name} ({self.party})"

    @property
    def photo_src(self) -> str | None:
        if self.photo_data:
            return self.photo_data
        if self.photo:
            return self.photo.url
        return None

    @property
    def initials(self) -> str:
        parts = [p for p in self.full_name.strip().split() if p]
        if not parts:
            return '?'
        if len(parts) == 1:
            return parts[0][:2].upper()
        return (parts[0][0] + parts[-1][0]).upper()


class Vote(models.Model):
    """
    Anonymous cast ballot.
    CRITICAL PRIVACY RULE: Must NEVER contain any ForeignKey or link to Voter or User.
    """

    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name='votes')
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='votes')
    cast_at = models.DateTimeField(auto_now_add=True)
    ip_hash = models.CharField(max_length=64)
    device_hash = models.CharField(max_length=64)

    class Meta:
        ordering = ['-cast_at']
        indexes = [
            models.Index(fields=['candidate'], name='vote_candidate_idx'),
            models.Index(fields=['location'], name='vote_location_idx'),
            models.Index(fields=['cast_at'], name='vote_cast_at_idx'),
        ]

    def __str__(self):
        return f"Vote(#{self.pk}, {self.location.name}, {self.cast_at:%Y-%m-%d %H:%M})"


class ElectionSetting(models.Model):
    """Single-row election configuration and state."""

    class State(models.TextChoices):
        OPEN = 'OPEN', 'Furan'
        PAUSED = 'PAUSED', 'La joojiyay'
        CLOSED = 'CLOSED', 'Xidhan'

    name = models.CharField(max_length=200, default='Doorashada Guud 2026')
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    state = models.CharField(max_length=16, choices=State.choices, default=State.OPEN)
    allow_self_registration = models.BooleanField(default=True)
    show_public_results = models.BooleanField(default=False)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='election_updates',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Election Setting'
        verbose_name_plural = 'Election Settings'

    def __str__(self):
        return f"{self.name} [{self.state}]"

    @classmethod
    def get_solo(cls):
        now = timezone.now()
        obj, _ = cls.objects.get_or_create(
            pk=1,
            defaults={
                'name': 'Doorashada Guud 2026',
                'start_at': now - timedelta(hours=1),
                'end_at': now + timedelta(days=2),
                'state': cls.State.OPEN,
                'allow_self_registration': True,
                'show_public_results': False,
            },
        )
        return obj
