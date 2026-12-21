import hashlib
import hmac
from datetime import timedelta
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from .models import AuditLog, Notification


def get_client_ip(request) -> str | None:
    """Extract client IP address safely."""
    if not request:
        return None
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def hmac_hash(raw_value: str) -> str:
    """Create a keyed HMAC-SHA256 hex digest so IPs and devices cannot be reversed."""
    secret = (settings.VOTE_HASH_SECRET or settings.SECRET_KEY).encode('utf-8')
    return hmac.new(secret, (raw_value or '').encode('utf-8'), hashlib.sha256).hexdigest()


def get_request_hashes(request) -> tuple[str, str]:
    """Return (ip_hash, device_hash) for a request without storing raw identifiers."""
    ip = get_client_ip(request) or 'unknown'
    ua = request.META.get('HTTP_USER_AGENT', '') if request else ''
    accept_lang = request.META.get('HTTP_ACCEPT_LANGUAGE', '') if request else ''
    return hmac_hash(ip), hmac_hash(f'{ua}|{accept_lang}')


def log_audit(actor=None, action: str = '', details: dict | None = None, ip: str | None = None, request=None):
    """Write an audit entry while enforcing vote-secrecy constraints."""
    safe_details = dict(details or {})
    # Secrecy safeguard: never allow voter_id and candidate_id together in an audit log
    if 'candidate_id' in safe_details and ('voter_id' in safe_details or 'voter' in safe_details):
        safe_details.pop('candidate_id', None)
        safe_details.pop('candidate', None)
    if request and not ip:
        ip = get_client_ip(request)
    return AuditLog.objects.create(
        actor=actor if getattr(actor, 'is_authenticated', False) else None,
        action=action,
        details=safe_details,
        ip=ip,
    )


def create_notification(title: str, body: str, notif_type: str = Notification.Type.INFO):
    """Create an admin notification."""
    return Notification.objects.create(title=title, body=body, type=notif_type)


def check_vote_fraud_anomalies(ip_hash: str, location_id: int, ip_raw: str | None = None):
    """
    Detect suspicious voting patterns without linking voter identity to ballot choice:
    1) Excessive votes from same IP hash in 1 minute
    2) Excessive votes system-wide in 1 minute
    """
    from voting.models import Vote

    one_min_ago = timezone.now() - timedelta(minutes=1)
    ip_votes_1m = Vote.objects.filter(ip_hash=ip_hash, cast_at__gte=one_min_ago).count()
    if ip_votes_1m >= 10:
        alert_key = f'fraud_ip_alert:{ip_hash[:16]}'
        if not cache.get(alert_key):
            cache.set(alert_key, True, 300)
            log_audit(
                action='SECURITY_ANOMALY_IP_BURST',
                details={'votes_last_minute': ip_votes_1m, 'location_id': location_id},
                ip=ip_raw,
            )
            create_notification(
                title='Digniin Amni: Codad badan oo hal IP ah',
                body=f'{ip_votes_1m} cod ayaa hal daqiiqo gudaheed ka yimid hal IP.',
                notif_type=Notification.Type.ALERT,
            )

    total_votes_1m = Vote.objects.filter(cast_at__gte=one_min_ago).count()
    if total_votes_1m >= 100:
        spike_key = 'fraud_spike_alert'
        if not cache.get(spike_key):
            cache.set(spike_key, True, 300)
            log_audit(
                action='SECURITY_ANOMALY_TRAFFIC_SPIKE',
                details={'votes_last_minute': total_votes_1m},
                ip=ip_raw,
            )
            create_notification(
                title='Digniin Amni: Codad xad-dhaaf ah',
                body=f'{total_votes_1m} cod ayaa la dhiibtay hal daqiiqo gudaheed.',
                notif_type=Notification.Type.ALERT,
            )
