from django.db import transaction
from django.db.models import Count, Q
from django.db.models.functions import TruncMinute
from django.utils import timezone

from accounts.models import Voter
from core.models import Location, Notification
from core.security import (
    check_vote_fraud_anomalies,
    create_notification,
    get_client_ip,
    get_request_hashes,
    log_audit,
)
from .models import Candidate, ElectionSetting, Vote


class VoteCastError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400):
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def get_effective_election_status(setting: ElectionSetting) -> str:
    """Return effective status accounting for start_at and end_at."""
    now = timezone.now()
    if setting.state == ElectionSetting.State.CLOSED or now >= setting.end_at:
        return 'CLOSED'
    if setting.state == ElectionSetting.State.PAUSED:
        return 'PAUSED'
    if now < setting.start_at:
        return 'NOT_STARTED'
    return 'OPEN'


def get_status_label_so(effective_status: str) -> str:
    return {
        'OPEN': 'Furan',
        'PAUSED': 'La joojiyay',
        'CLOSED': 'Xidhan',
        'NOT_STARTED': 'Wali ma bilaabin',
    }.get(effective_status, 'Xidhan')


def sync_election_time_state(setting: ElectionSetting) -> bool:
    """
    Auto-close the election if end_at has passed and it is not already CLOSED.
    Returns True if state changed to CLOSED.
    """
    now = timezone.now()
    if setting.state != ElectionSetting.State.CLOSED and now >= setting.end_at:
        setting.state = ElectionSetting.State.CLOSED
        setting.save(update_fields=['state', 'updated_at'])
        log_audit(
            action='ELECTION_AUTO_CLOSED',
            details={'end_at': setting.end_at.isoformat()},
        )
        create_notification(
            title='Codaynta si otomaatig ah ayay u xidhantay',
            body=f'Waqtigii doorashada ({setting.name}) wuu dhammaaday, codayntana si rasmi ah ayaa loo xidhay.',
            notif_type=Notification.Type.INFO,
        )
        return True
    return False


def cast_vote_atomic(voter_id: int, candidate_id: int, request=None) -> tuple[Candidate, Vote]:
    """
    Execute the full ballot casting inside ONE atomic transaction with row-level locking:
    (a) Lock & verify Voter (not blocked, has_voted=False)
    (b) Lock & verify ElectionSetting (OPEN & within start_at..end_at)
    (c) Verify Location is ACTIVE and Candidate is active
    (d) Create anonymous Vote record (NO link to Voter)
    (e) Atomically mark Voter.has_voted = True, voted_at = now
    """
    ip_hash, device_hash = get_request_hashes(request)
    raw_ip = get_client_ip(request)
    now = timezone.now()

    with transaction.atomic():
        # (a) Lock Voter row
        try:
            voter = Voter.objects.select_for_update().select_related('location').get(pk=voter_id)
        except Voter.DoesNotExist:
            raise VoteCastError('VOTER_NOT_FOUND', 'Codeeyaha lama helin.', 404)

        if voter.is_blocked:
            raise VoteCastError('BLOCKED', 'Akoonkaaga waa la xannibay.', 403)
        if voter.has_voted:
            raise VoteCastError('ALREADY_VOTED', 'Horey ayaad u codaysay.', 403)

        # (b) Lock ElectionSetting row and check time/state
        setting = ElectionSetting.objects.select_for_update().get(pk=ElectionSetting.get_solo().pk)
        if sync_election_time_state(setting):
            raise VoteCastError('CLOSED', 'Codaynta waa xidhantahay.', 403)

        eff_status = get_effective_election_status(setting)
        if eff_status == 'NOT_STARTED':
            raise VoteCastError('NOT_STARTED', 'Codaynta wali ma bilaaban.', 403)
        if eff_status == 'PAUSED':
            raise VoteCastError('PAUSED', 'Codaynta waa la joojiyay.', 403)
        if eff_status == 'CLOSED':
            raise VoteCastError('CLOSED', 'Codaynta waa xidhantahay.', 403)

        # (c) Verify location and candidate
        if voter.location.status != Location.Status.ACTIVE:
            raise VoteCastError('LOCATION_SUSPENDED', 'Goobtaada codaynta waa laga joojiyay.', 403)

        try:
            candidate = Candidate.objects.get(pk=candidate_id, is_active=True)
        except Candidate.DoesNotExist:
            raise VoteCastError('CANDIDATE_NOT_FOUND', 'Musharaxa lama helin ama ma shaqaynayo.', 404)

        # (e) Atomic compare-and-set on Voter first so concurrent SQLite/MySQL calls cannot double-vote
        updated = Voter.objects.filter(pk=voter.pk, has_voted=False).update(
            has_voted=True,
            voted_at=now,
        )
        if updated != 1:
            raise VoteCastError('ALREADY_VOTED', 'Horey ayaad u codaysay.', 403)

        # (d) Insert anonymous Vote (zero reference to voter)
        vote = Vote.objects.create(
            candidate=candidate,
            location=voter.location,
            ip_hash=ip_hash,
            device_hash=device_hash,
        )

        # Trigger live broadcast & fraud check after commit
        location_id = voter.location_id

        def _after_commit():
            check_vote_fraud_anomalies(ip_hash=ip_hash, location_id=location_id, ip_raw=raw_ip)
            from dashboard.broadcast import broadcast_results_update
            broadcast_results_update()

        transaction.on_commit(_after_commit)

    return candidate, vote


def compute_results_payload(include_notifications: bool = False) -> dict:
    """
    Compute live election KPIs, sorted candidate standings with accurate tie handling
    ('Hoggaamiye' on ALL tied top candidates, 'Isle'eg: ...' when closed & tied),
    location breakdown, and timeline series.
    """
    setting = ElectionSetting.get_solo()
    sync_election_time_state(setting)
    effective_status = get_effective_election_status(setting)

    total_voters = Voter.objects.count()
    votes_cast = Vote.objects.count()
    remaining_voters = max(total_voters - votes_cast, 0)
    turnout_pct = round((votes_cast / total_voters) * 100, 1) if total_voters > 0 else 0.0

    # Candidates ordered by votes DESC, then position ASC, full_name ASC
    candidate_qs = (
        Candidate.objects.filter(is_active=True)
        .annotate(vote_count=Count('votes'))
        .order_by('-vote_count', 'position', 'full_name')
    )
    candidates_list = list(candidate_qs)
    max_votes = max((c.vote_count for c in candidates_list), default=0)

    candidates_data = []
    leaders = []
    for c in candidates_list:
        is_leader = max_votes > 0 and c.vote_count == max_votes
        pct = round((c.vote_count / votes_cast) * 100, 1) if votes_cast > 0 else 0.0
        if is_leader:
            leaders.append(c.full_name)
        candidates_data.append({
            'id': c.id,
            'full_name': c.full_name,
            'party': c.party,
            'bio': c.bio,
            'photo_url': c.photo.url if c.photo else None,
            'initials': c.initials,
            'color': c.color,
            'position': c.position,
            'votes': c.vote_count,
            'percentage': pct,
            'is_leader': is_leader,
        })

    is_tie = len(leaders) > 1
    if votes_cast == 0:
        outcome_label = 'Wali cod lama dhiiban'
    elif is_tie:
        outcome_label = f"Isle'eg: {', '.join(leaders)}"
    else:
        outcome_label = leaders[0]

    # Locations sorted by votes DESC
    locations_qs = (
        Location.objects.annotate(
            vote_count=Count('votes', distinct=True),
            registered_count=Count('voters', distinct=True),
            voted_count=Count('voters', filter=Q(voters__has_voted=True), distinct=True),
        )
        .order_by('-vote_count', 'name')
    )
    max_loc_votes = max((loc.vote_count for loc in locations_qs), default=0)
    locations_data = []
    for loc in locations_qs:
        loc_turnout = round((loc.voted_count / loc.registered_count) * 100, 1) if loc.registered_count > 0 else 0.0
        share_pct = round((loc.vote_count / votes_cast) * 100, 1) if votes_cast > 0 else 0.0
        bar_pct = round((loc.vote_count / max_loc_votes) * 100, 1) if max_loc_votes > 0 else 0.0
        locations_data.append({
            'id': loc.id,
            'name': loc.name,
            'region': loc.region,
            'status': loc.status,
            'latitude': float(loc.latitude) if loc.latitude is not None else None,
            'longitude': float(loc.longitude) if loc.longitude is not None else None,
            'votes': loc.vote_count,
            'registered_voters': loc.registered_count,
            'turnout_pct': loc_turnout,
            'share_pct': share_pct,
            'bar_pct': bar_pct,
        })

    # Timeline (cumulative votes per minute bucket)
    timeline_rows = (
        Vote.objects.annotate(bucket=TruncMinute('cast_at'))
        .values('bucket')
        .annotate(count=Count('id'))
        .order_by('bucket')
    )
    timeline = []
    cumulative = 0
    for row in timeline_rows:
        cumulative += row['count']
        b = row['bucket']
        local_b = timezone.localtime(b) if b else timezone.localtime(timezone.now())
        timeline.append({
            'time': local_b.strftime('%H:%M'),
            'iso': local_b.isoformat(),
            'votes': row['count'],
            'cumulative': cumulative,
        })

    payload = {
        'timestamp': timezone.localtime(timezone.now()).isoformat(),
        'election': {
            'name': setting.name,
            'state': setting.state,
            'effective_status': effective_status,
            'status_label': get_status_label_so(effective_status),
            'start_at': setting.start_at.isoformat(),
            'end_at': setting.end_at.isoformat(),
            'allow_self_registration': setting.allow_self_registration,
            'show_public_results': setting.show_public_results,
        },
        'kpis': {
            'total_voters': total_voters,
            'votes_cast': votes_cast,
            'turnout_pct': turnout_pct,
            'remaining_voters': remaining_voters,
        },
        'candidates': candidates_data,
        'leaders': leaders,
        'is_tie': is_tie,
        'outcome_label': outcome_label,
        'locations': locations_data,
        'timeline': timeline,
    }

    if include_notifications:
        payload['notifications'] = [
            {
                'id': n.id,
                'title': n.title,
                'body': n.body,
                'type': n.type,
                'is_read': n.is_read,
                'created_at': timezone.localtime(n.created_at).strftime('%Y-%m-%d %H:%M'),
            }
            for n in Notification.objects.all()[:15]
        ]
        payload['unread_notifications'] = Notification.objects.filter(is_read=False).count()

    return payload
