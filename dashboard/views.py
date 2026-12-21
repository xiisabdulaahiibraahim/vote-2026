import pyotp
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from accounts.models import AdminProfile
from accounts.services import ROLE_OBSERVER, ROLE_SUPER_ADMIN, get_user_role, is_dashboard_user
from core.security import get_client_ip, log_audit
from voting.services import compute_results_payload


@require_http_methods(['GET', 'POST'])
def admin_login_view(request):
    if request.user.is_authenticated and is_dashboard_user(request.user):
        return redirect('dashboard:index')

    error = None
    require_totp = False
    username_val = ''

    if request.method == 'POST':
        username_val = (request.POST.get('username') or '').strip()
        password = request.POST.get('password') or ''
        totp_code = (request.POST.get('totp_code') or '').strip()

        user = authenticate(request, username=username_val, password=password)
        if user is None or not is_dashboard_user(user):
            log_audit(action='ADMIN_LOGIN_FAILED', details={'username': username_val}, request=request)
            error = 'Magaca isticmaalaha ama password-ka waa khalad.'
        else:
            profile, _ = AdminProfile.objects.get_or_create(user=user)
            if profile.totp_enabled and profile.totp_secret:
                if not totp_code:
                    require_totp = True
                    error = 'Fadlan geli koodhka 2FA (TOTP).'
                elif not pyotp.TOTP(profile.totp_secret).verify(totp_code, valid_window=1):
                    log_audit(actor=user, action='ADMIN_2FA_FAILED', request=request)
                    require_totp = True
                    error = 'Koodhka 2FA waa khalad.'
                else:
                    login(request, user)
                    log_audit(actor=user, action='ADMIN_LOGIN_SUCCESS', details={'2fa': True}, request=request)
                    return redirect('dashboard:index')
            else:
                login(request, user)
                log_audit(actor=user, action='ADMIN_LOGIN_SUCCESS', details={'2fa': False}, request=request)
                return redirect('dashboard:index')

    return render(
        request,
        'dashboard/login.html',
        {'error': error, 'require_totp': require_totp, 'username_val': username_val},
    )


@require_http_methods(['POST', 'GET'])
def admin_logout_view(request):
    if request.user.is_authenticated and is_dashboard_user(request.user):
        log_audit(actor=request.user, action='ADMIN_LOGOUT', request=request)
    logout(request)
    return redirect('dashboard:login')


@login_required(login_url='/admin-panel/login/')
def dashboard_index_view(request):
    if not is_dashboard_user(request.user):
        return redirect('dashboard:login')

    role = get_user_role(request.user)
    initial_results = compute_results_payload(include_notifications=True)
    profile, _ = AdminProfile.objects.get_or_create(user=request.user)

    return render(
        request,
        'dashboard/index.html',
        {
            'user_role': role,
            'is_read_only': role == ROLE_OBSERVER,
            'is_super_admin': role == ROLE_SUPER_ADMIN,
            'initial_results': initial_results,
            'totp_enabled': profile.totp_enabled,
        },
    )


@login_required(login_url='/admin-panel/login/')
@require_http_methods(['GET', 'POST'])
def admin_totp_setup_view(request):
    if not is_dashboard_user(request.user):
        return redirect('dashboard:login')

    profile, _ = AdminProfile.objects.get_or_create(user=request.user)
    if not profile.totp_secret:
        profile.totp_secret = pyotp.random_base32()
        profile.save(update_fields=['totp_secret'])

    message = None
    error = None
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'enable':
            code = (request.POST.get('code') or '').strip()
            if pyotp.TOTP(profile.totp_secret).verify(code, valid_window=1):
                profile.totp_enabled = True
                profile.save(update_fields=['totp_enabled'])
                log_audit(actor=request.user, action='ADMIN_2FA_ENABLED', request=request)
                message = '2FA waa la shiday.'
            else:
                error = 'Koodhka xaqiijinta waa khalad.'
        elif action == 'disable':
            profile.totp_enabled = False
            profile.totp_secret = pyotp.random_base32()
            profile.save(update_fields=['totp_enabled', 'totp_secret'])
            log_audit(actor=request.user, action='ADMIN_2FA_DISABLED', request=request)
            message = '2FA waa la damiyay.'

    provisioning_uri = pyotp.TOTP(profile.totp_secret).provisioning_uri(
        name=request.user.username,
        issuer_name='Doorasho Online',
    )
    return render(
        request,
        'dashboard/totp.html',
        {
            'profile': profile,
            'provisioning_uri': provisioning_uri,
            'message': message,
            'error': error,
        },
    )
