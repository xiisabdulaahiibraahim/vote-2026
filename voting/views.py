from django.contrib.auth import login, logout
from django.core import signing
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from accounts.models import Voter
from accounts.services import (
    VoterAuthError,
    authenticate_voter,
    create_voter_account,
    validate_pin_format,
)
from core.models import Location
from core.security import log_audit
from dashboard.broadcast import broadcast_results_update
from .models import Candidate, ElectionSetting
from .services import (
    VoteCastError,
    cast_vote_atomic,
    compute_results_payload,
    get_effective_election_status,
    get_status_label_so,
    sync_election_time_state,
)


def landing_view(request):
    setting = ElectionSetting.get_solo()
    sync_election_time_state(setting)
    effective_status = get_effective_election_status(setting)
    candidates = Candidate.objects.filter(is_active=True).order_by('position', 'full_name')
    target_iso = setting.start_at.isoformat() if effective_status == 'NOT_STARTED' else setting.end_at.isoformat()

    return render(
        request,
        'voting/landing.html',
        {
            'setting': setting,
            'effective_status': effective_status,
            'status_label': get_status_label_so(effective_status),
            'candidates': candidates,
            'target_iso': target_iso,
            'show_public_results': setting.show_public_results and effective_status == 'CLOSED',
        },
    )


@require_http_methods(['GET', 'POST'])
def voter_login_view(request):
    if request.user.is_authenticated and hasattr(request.user, 'voter_profile'):
        if not request.user.voter_profile.has_voted:
            return redirect('voting:ballot')

    setting = ElectionSetting.get_solo()
    sync_election_time_state(setting)
    error = None
    voter_id_val = ''

    if request.method == 'POST':
        voter_id_val = (request.POST.get('voter_id') or '').strip()
        pin = (request.POST.get('pin') or '').strip()
        try:
            voter = authenticate_voter(voter_id_val, pin, request=request)
            login(request, voter.user)
            log_audit(actor=voter.user, action='VOTER_LOGIN_SUCCESS', details={'voter_id': voter.voter_id}, request=request)
            return redirect('voting:ballot')
        except VoterAuthError as exc:
            error = exc.message

    return render(
        request,
        'voting/login.html',
        {
            'setting': setting,
            'error': error,
            'voter_id_val': voter_id_val,
        },
    )


@require_http_methods(['GET', 'POST'])
def voter_register_view(request):
    setting = ElectionSetting.get_solo()
    sync_election_time_state(setting)
    effective_status = get_effective_election_status(setting)
    active_locations = Location.objects.filter(status=Location.Status.ACTIVE).order_by('name')

    error = None
    created_voter = None

    if request.method == 'POST':
        if not setting.allow_self_registration:
            error = 'Is-diiwaangelinta hadda way xidhantahay.'
        elif effective_status == 'CLOSED':
            error = 'Codaynta waa xidhantahay.'
        else:
            full_name = (request.POST.get('full_name') or '').strip()
            location_id = request.POST.get('location_id')
            raw_pin = (request.POST.get('pin') or '').strip()
            phone = (request.POST.get('phone') or '').strip() or None

            if not full_name:
                error = 'Magaca oo buuxa waa qasab.'
            elif not validate_pin_format(raw_pin):
                error = 'PIN-ku waa inuu ahaadaa 4 ilaa 6 lambar.'
            elif phone and Voter.objects.filter(phone=phone).exists():
                error = 'Lambarkan telefoonka horey ayaa loo diiwaangeliyay.'
            else:
                try:
                    loc = Location.objects.get(pk=location_id, status=Location.Status.ACTIVE)
                    created_voter, _ = create_voter_account(
                        full_name=full_name,
                        location=loc,
                        raw_pin=raw_pin,
                        phone=phone,
                        registered_via=Voter.RegisteredVia.SELF,
                    )
                    log_audit(
                        action='VOTER_SELF_REGISTERED',
                        details={'voter_id': created_voter.voter_id, 'location': loc.name},
                        request=request,
                    )
                    broadcast_results_update()
                except Location.DoesNotExist:
                    error = 'Fadlan dooro goob shaqaynaysa.'
                except ValueError as exc:
                    error = str(exc)

    return render(
        request,
        'voting/register.html',
        {
            'setting': setting,
            'effective_status': effective_status,
            'locations': active_locations,
            'error': error,
            'created_voter': created_voter,
        },
    )


@require_http_methods(['GET', 'POST'])
def ballot_view(request):
    if not request.user.is_authenticated or not hasattr(request.user, 'voter_profile'):
        return redirect('voting:login')

    voter = request.user.voter_profile
    if voter.has_voted:
        logout(request)
        return redirect('voting:login')

    setting = ElectionSetting.get_solo()
    sync_election_time_state(setting)
    effective_status = get_effective_election_status(setting)
    if effective_status != 'OPEN' or voter.is_blocked or voter.location.status != Location.Status.ACTIVE:
        logout(request)
        return redirect('voting:login')

    error = None
    if request.method == 'POST':
        candidate_id = request.POST.get('candidate_id')
        try:
            candidate, _ = cast_vote_atomic(voter_id=voter.pk, candidate_id=int(candidate_id), request=request)
            logout(request)
            token = signing.dumps({'candidate_name': candidate.full_name}, salt='vote-success')
            return redirect(f'/success/?t={token}')
        except (ValueError, TypeError):
            error = 'Fadlan dooro musharax sax ah.'
        except VoteCastError as exc:
            error = exc.message

    candidates = Candidate.objects.filter(is_active=True).order_by('position', 'full_name')
    return render(
        request,
        'voting/ballot.html',
        {
            'voter': voter,
            'setting': setting,
            'candidates': candidates,
            'error': error,
        },
    )


def vote_success_view(request):
    token = request.GET.get('t') or ''
    candidate_name = None
    if token:
        try:
            data = signing.loads(token, salt='vote-success', max_age=300)
            candidate_name = data.get('candidate_name')
        except signing.BadSignature:
            candidate_name = None

    if not candidate_name:
        return redirect('voting:landing')

    return render(
        request,
        'voting/success.html',
        {'candidate_name': candidate_name},
    )


def voter_logout_view(request):
    if request.user.is_authenticated:
        logout(request)
    return redirect('voting:landing')


def public_results_view(request):
    setting = ElectionSetting.get_solo()
    sync_election_time_state(setting)
    effective_status = get_effective_election_status(setting)
    allowed = setting.show_public_results and effective_status == 'CLOSED'
    payload = compute_results_payload(include_notifications=False) if allowed else None

    return render(
        request,
        'voting/public_results.html',
        {
            'allowed': allowed,
            'setting': setting,
            'effective_status': effective_status,
            'results': payload,
        },
    )
