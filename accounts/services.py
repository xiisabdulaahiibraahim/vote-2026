import re
import secrets
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import transaction
from django.utils import timezone

from core.models import Location, Notification
from core.security import create_notification, get_client_ip, log_audit
from .models import Voter

User = get_user_model()

ROLE_SUPER_ADMIN = 'Super Admin'
ROLE_ADMIN = 'Admin'
ROLE_OBSERVER = 'Observer'
ALL_DASHBOARD_ROLES = (ROLE_SUPER_ADMIN, ROLE_ADMIN, ROLE_OBSERVER)

PIN_REGEX = re.compile(r'^\d{4,6}$')
VOTER_ID_REGEX = re.compile(r'^V(\d+)$', re.IGNORECASE)

MAX_FAILED_ATTEMPTS = 5
LOCK_DURATION_MINUTES = 15


def ensure_admin_groups():
    """Ensure Super Admin, Admin, and Observer Django groups exist."""
    for role_name in ALL_DASHBOARD_ROLES:
        Group.objects.get_or_create(name=role_name)


def get_user_role(user) -> str | None:
    if not user or not user.is_authenticated:
        return None
    if user.is_superuser or user.groups.filter(name=ROLE_SUPER_ADMIN).exists():
        return ROLE_SUPER_ADMIN
    if user.groups.filter(name=ROLE_ADMIN).exists():
        return ROLE_ADMIN
    if user.groups.filter(name=ROLE_OBSERVER).exists():
        return ROLE_OBSERVER
    return None


def is_dashboard_user(user) -> bool:
    return get_user_role(user) in ALL_DASHBOARD_ROLES


def can_edit_dashboard(user) -> bool:
    return get_user_role(user) in (ROLE_SUPER_ADMIN, ROLE_ADMIN)


def is_super_admin(user) -> bool:
    return get_user_role(user) == ROLE_SUPER_ADMIN


def validate_pin_format(raw_pin: str) -> bool:
    return bool(raw_pin and PIN_REGEX.match(str(raw_pin).strip()))


def generate_random_pin(length: int = 4) -> str:
    """Cryptographically secure random numeric PIN (4 to 6 digits)."""
    length = max(4, min(6, int(length)))
    return ''.join(str(secrets.randbelow(10)) for _ in range(length))


def generate_next_voter_id() -> str:
    """
    Compute the next sequential voter ID (V001, V002, ..., V021...)
    from the highest existing numeric suffix rather than count().
    """
    existing_ids = Voter.objects.values_list('voter_id', flat=True)
    max_num = 0
    for vid in existing_ids:
        match = VOTER_ID_REGEX.match((vid or '').strip())
        if match:
            num = int(match.group(1))
            if num > max_num:
                max_num = num
    return f'V{max_num + 1:03d}'


def create_voter_account(
    full_name: str,
    location: Location,
    raw_pin: str | None = None,
    phone: str | None = None,
    registered_via: str = Voter.RegisteredVia.ADMIN,
) -> tuple[Voter, str]:
    """Create a Django User + Voter atomically with hashed PIN and unique V-ID."""
    clean_name = (full_name or '').strip()
    if not clean_name:
        raise ValueError('Magaca codeeyaha waa qasab.')

    clean_phone = (phone or '').strip() or None
    if raw_pin is not None and str(raw_pin).strip() != '':
        pin_to_use = str(raw_pin).strip()
        if not validate_pin_format(pin_to_use):
            raise ValueError('PIN-ku waa inuu ahaadaa 4 ilaa 6 lambar.')
    else:
        pin_to_use = generate_random_pin(4)

    with transaction.atomic():
        # Lock existing voters table rows where supported to prevent ID race conditions
        list(Voter.objects.select_for_update().order_by('-id')[:1])
        voter_id = generate_next_voter_id()
        user = User(username=voter_id, first_name=clean_name[:150], is_active=True)
        user.set_unusable_password()
        user.save()

        voter = Voter(
            user=user,
            voter_id=voter_id,
            full_name=clean_name,
            phone=clean_phone,
            location=location,
            registered_via=registered_via,
        )
        voter.set_pin(pin_to_use)
        voter.save()
        return voter, pin_to_use


class VoterAuthError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400):
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def authenticate_voter(voter_id: str, raw_pin: str, request=None) -> Voter:
    """
    Validate voter credentials, rate limiting, block/voted status,
    location status, and election timing/state.
    """
    from voting.models import ElectionSetting
    from voting.services import get_effective_election_status, sync_election_time_state

    vid = (voter_id or '').strip().upper()
    pin = (raw_pin or '').strip()
    ip = get_client_ip(request)

    if not vid or not pin:
        raise VoterAuthError('INVALID_CREDENTIALS', 'ID ama PIN waa khalad.', 401)

    try:
        voter = Voter.objects.select_related('user', 'location').get(voter_id__iexact=vid)
    except Voter.DoesNotExist:
        log_audit(action='VOTER_LOGIN_UNKNOWN_ID', details={'voter_id': vid}, ip=ip)
        raise VoterAuthError('INVALID_CREDENTIALS', 'ID ama PIN waa khalad.', 401)

    now = timezone.now()

    if voter.is_blocked:
        log_audit(action='VOTER_LOGIN_BLOCKED', details={'voter_id': voter.voter_id}, ip=ip)
        raise VoterAuthError('BLOCKED', 'Akoonkaaga waa la xannibay.', 403)

    if voter.locked_until and voter.locked_until > now:
        raise VoterAuthError(
            'LOCKED',
            'Isku dayo badan oo khaldan awgood, akoonka waxaa la xannibay 15 daqiiqo.',
            429,
        )

    if not voter.check_pin(pin):
        voter.failed_attempts += 1
        update_fields = ['failed_attempts']
        if voter.failed_attempts >= MAX_FAILED_ATTEMPTS:
            voter.locked_until = now + timedelta(minutes=LOCK_DURATION_MINUTES)
            update_fields.append('locked_until')
            log_audit(
                action='VOTER_LOCKED_BRUTE_FORCE',
                details={'voter_id': voter.voter_id, 'failed_attempts': voter.failed_attempts},
                ip=ip,
            )
            create_notification(
                title='Digniin Amni: Isku dayo galitaan badan',
                body=f'Codeeyaha {voter.voter_id} waxaa lagu xannibay 15 daqiiqo kadib 5 isku day oo khaldan.',
                notif_type=Notification.Type.ALERT,
            )
        else:
            log_audit(
                action='VOTER_LOGIN_BAD_PIN',
                details={'voter_id': voter.voter_id, 'failed_attempts': voter.failed_attempts},
                ip=ip,
            )
        voter.save(update_fields=update_fields)
        if voter.locked_until and voter.locked_until > now:
            raise VoterAuthError(
                'LOCKED',
                'Isku dayo badan oo khaldan awgood, akoonka waxaa la xannibay 15 daqiiqo.',
                429,
            )
        raise VoterAuthError('INVALID_CREDENTIALS', 'ID ama PIN waa khalad.', 401)

    # Reset failed attempts on valid PIN
    if voter.failed_attempts or voter.locked_until:
        voter.failed_attempts = 0
        voter.locked_until = None
        voter.save(update_fields=['failed_attempts', 'locked_until'])

    if voter.has_voted:
        raise VoterAuthError('ALREADY_VOTED', 'Horey ayaad u codaysay.', 403)

    if voter.location.status != Location.Status.ACTIVE:
        raise VoterAuthError('LOCATION_SUSPENDED', 'Goobtaada codaynta waa laga joojiyay.', 403)

    setting = ElectionSetting.get_solo()
    sync_election_time_state(setting)
    status = get_effective_election_status(setting)
    if status == 'NOT_STARTED':
        raise VoterAuthError('NOT_STARTED', 'Codaynta wali ma bilaaban.', 403)
    if status == 'PAUSED':
        raise VoterAuthError('PAUSED', 'Codaynta waa la joojiyay.', 403)
    if status == 'CLOSED':
        raise VoterAuthError('CLOSED', 'Codaynta waa xidhantahay.', 403)

    return voter
