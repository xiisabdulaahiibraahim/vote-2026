import csv
import io
from datetime import datetime
from django.contrib.auth import login, logout
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count, Q
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django_ratelimit.decorators import ratelimit
from django.utils.decorators import method_decorator
from openpyxl import load_workbook
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import Voter
from accounts.services import (
    VoterAuthError,
    authenticate_voter,
    create_voter_account,
    generate_random_pin,
    validate_pin_format,
)
from core.models import AuditLog, BackupLog, Location, Notification
from core.security import create_notification, log_audit
from core.tasks import run_database_backup
from dashboard.broadcast import broadcast_results_update
from dashboard.exports import export_results_csv, export_results_pdf, export_results_xlsx
from voting.models import (
    Candidate,
    ElectionSetting,
    file_to_data_url,
    validate_and_resize_candidate_photo,
)
from voting.services import (
    VoteCastError,
    cast_vote_atomic,
    compute_results_payload,
    get_effective_election_status,
    get_status_label_so,
    sync_election_time_state,
)
from .permissions import IsAuthenticatedVoter, IsDashboardEditor, IsDashboardViewer
from .serializers import (
    AuditLogSerializer,
    BackupLogSerializer,
    CandidateSerializer,
    LocationSerializer,
    NotificationSerializer,
    VoterAdminSerializer,
)


# ==================== VOTER / PUBLIC API ====================


@method_decorator(ratelimit(key='ip', rate='30/m', block=False), name='dispatch')
class VoterLoginAPIView(APIView):
    def post(self, request):
        if getattr(request, 'limited', False):
            return Response(
                {'error': 'Isku dayo badan ayaad samaysay. Fadlan sug daqiiqad.'},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        voter_id = request.data.get('voter_id', '')
        pin = request.data.get('pin', '')
        try:
            voter = authenticate_voter(voter_id, pin, request=request)
        except VoterAuthError as exc:
            return Response({'code': exc.code, 'error': exc.message}, status=exc.status_code)

        login(request, voter.user)
        log_audit(actor=voter.user, action='VOTER_LOGIN_SUCCESS', details={'voter_id': voter.voter_id}, request=request)
        return Response({
            'ok': True,
            'voter': {
                'voter_id': voter.voter_id,
                'full_name': voter.full_name,
                'location': voter.location.name,
            },
        })


@method_decorator(ratelimit(key='ip', rate='15/m', block=False), name='dispatch')
class VoterRegisterAPIView(APIView):
    def post(self, request):
        if getattr(request, 'limited', False):
            return Response(
                {'error': 'Isku dayo badan ayaad samaysay. Fadlan sug daqiiqad.'},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        setting = ElectionSetting.get_solo()
        sync_election_time_state(setting)
        if not setting.allow_self_registration:
            return Response(
                {'error': 'Is-diiwaangelinta codeeyaha hadda way xidhantahay.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        if get_effective_election_status(setting) == 'CLOSED':
            return Response(
                {'error': 'Codaynta waa xidhantahay, is-diiwaangelin lama samayn karo.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        full_name = (request.data.get('full_name') or '').strip()
        location_id = request.data.get('location_id')
        raw_pin = (request.data.get('pin') or '').strip()
        phone = (request.data.get('phone') or '').strip() or None

        if not full_name:
            return Response({'error': 'Magaca oo buuxa waa qasab.'}, status=status.HTTP_400_BAD_REQUEST)
        if not validate_pin_format(raw_pin):
            return Response({'error': 'PIN-ku waa inuu ahaadaa 4 ilaa 6 lambar.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            location = Location.objects.get(pk=location_id, status=Location.Status.ACTIVE)
        except Location.DoesNotExist:
            return Response({'error': 'Fadlan dooro goob shaqaynaysa (ACTIVE).'}, status=status.HTTP_400_BAD_REQUEST)

        if phone and Voter.objects.filter(phone=phone).exists():
            return Response({'error': 'Lambarkan telefoonka horey ayaa loo diiwaangeliyay.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            voter, _ = create_voter_account(
                full_name=full_name,
                location=location,
                raw_pin=raw_pin,
                phone=phone,
                registered_via=Voter.RegisteredVia.SELF,
            )
        except ValueError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        log_audit(
            action='VOTER_SELF_REGISTERED',
            details={'voter_id': voter.voter_id, 'location': location.name},
            request=request,
        )
        broadcast_results_update()
        return Response(
            {
                'ok': True,
                'voter_id': voter.voter_id,
                'full_name': voter.full_name,
                'location': location.name,
                'message': f'ID-gaaga: {voter.voter_id}, xasuuso PIN-kaaga',
            },
            status=status.HTTP_201_CREATED,
        )


class VoterLogoutAPIView(APIView):
    def post(self, request):
        if request.user.is_authenticated:
            logout(request)
        return Response({'ok': True})


class CandidateListAPIView(APIView):
    def get(self, request):
        candidates = Candidate.objects.filter(is_active=True).order_by('position', 'full_name')
        return Response({'candidates': CandidateSerializer(candidates, many=True).data})


class ElectionStatusAPIView(APIView):
    def get(self, request):
        setting = ElectionSetting.get_solo()
        sync_election_time_state(setting)
        eff = get_effective_election_status(setting)
        active_locations = Location.objects.filter(status=Location.Status.ACTIVE).order_by('name')
        return Response({
            'name': setting.name,
            'state': setting.state,
            'effective_status': eff,
            'status_label': get_status_label_so(eff),
            'start_at': setting.start_at.isoformat(),
            'end_at': setting.end_at.isoformat(),
            'server_now': timezone.now().isoformat(),
            'allow_self_registration': setting.allow_self_registration,
            'show_public_results': setting.show_public_results,
            'active_locations': LocationSerializer(active_locations, many=True).data,
        })


class CastVoteAPIView(APIView):
    permission_classes = [IsAuthenticatedVoter]

    def post(self, request):
        candidate_id = request.data.get('candidate_id')
        if not candidate_id:
            return Response({'error': 'Fadlan dooro musharax.'}, status=status.HTTP_400_BAD_REQUEST)

        voter = request.user.voter_profile
        try:
            candidate, _ = cast_vote_atomic(voter_id=voter.pk, candidate_id=int(candidate_id), request=request)
        except (ValueError, TypeError):
            return Response({'error': 'Musharax sax ah dooro.'}, status=status.HTTP_400_BAD_REQUEST)
        except VoteCastError as exc:
            return Response({'code': exc.code, 'error': exc.message}, status=exc.status_code)

        # Auto-logout immediately after vote is cast
        logout(request)

        return Response({
            'ok': True,
            'candidate_name': candidate.full_name,
            'message': f'Waxaad u codaysay {candidate.full_name}. Codkaagii waa la gudbiyey. Waad ku mahadsantahay codayntaada!',
        })


# ==================== ADMIN DASHBOARD API ====================


class AdminResultsAPIView(APIView):
    permission_classes = [IsDashboardViewer]

    def get(self, request):
        return Response(compute_results_payload(include_notifications=True))


class AdminStatsAPIView(APIView):
    permission_classes = [IsDashboardViewer]

    def get(self, request):
        payload = compute_results_payload(include_notifications=False)
        locs = payload['locations']
        highest_loc = locs[0] if locs else None
        lowest_loc = locs[-1] if locs else None
        return Response({
            'kpis': payload['kpis'],
            'election': payload['election'],
            'highest_location': highest_loc,
            'lowest_location': lowest_loc,
            'is_tie': payload['is_tie'],
            'leaders': payload['leaders'],
            'outcome_label': payload['outcome_label'],
        })


class AdminCandidateListCreateAPIView(APIView):
    permission_classes = [IsDashboardEditor]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        qs = Candidate.objects.annotate(votes_count_val=Count('votes')).order_by('position', 'full_name')
        data = []
        for c in qs:
            item = CandidateSerializer(c).data
            item['votes_count'] = c.votes_count_val
            data.append(item)
        return Response({'candidates': data})

    def post(self, request):
        full_name = (request.data.get('full_name') or '').strip()
        party = (request.data.get('party') or '').strip()
        bio = (request.data.get('bio') or '').strip()
        color = (request.data.get('color') or '#2563EB').strip()
        position = int(request.data.get('position') or 0)
        is_active = str(request.data.get('is_active', 'true')).lower() not in ('false', '0', 'no')

        if not full_name or not party:
            return Response({'error': 'Magaca iyo xisbiga musharaxa waa qasab.'}, status=status.HTTP_400_BAD_REQUEST)

        candidate = Candidate(
            full_name=full_name,
            party=party,
            bio=bio,
            color=color,
            position=position,
            is_active=is_active,
        )
        photo = request.FILES.get('photo')
        if photo:
            try:
                processed = validate_and_resize_candidate_photo(photo)
                candidate.photo_data = file_to_data_url(processed)
            except DjangoValidationError as exc:
                return Response({'error': exc.message}, status=status.HTTP_400_BAD_REQUEST)

        candidate.save()
        log_audit(
            actor=request.user,
            action='CANDIDATE_CREATED',
            details={'candidate_id': candidate.id, 'full_name': candidate.full_name},
            request=request,
        )
        broadcast_results_update()
        return Response({'candidate': CandidateSerializer(candidate).data}, status=status.HTTP_201_CREATED)


class AdminCandidateDetailAPIView(APIView):
    permission_classes = [IsDashboardEditor]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def _get_obj(self, pk):
        return Candidate.objects.filter(pk=pk).first()

    def get(self, request, pk):
        c = self._get_obj(pk)
        if not c:
            return Response({'error': 'Musharaxa lama helin.'}, status=status.HTTP_404_NOT_FOUND)
        return Response({'candidate': CandidateSerializer(c).data})

    def patch(self, request, pk):
        c = self._get_obj(pk)
        if not c:
            return Response({'error': 'Musharaxa lama helin.'}, status=status.HTTP_404_NOT_FOUND)

        if 'full_name' in request.data:
            val = (request.data.get('full_name') or '').strip()
            if not val:
                return Response({'error': 'Magacu ma bannaanaan karo.'}, status=status.HTTP_400_BAD_REQUEST)
            c.full_name = val
        if 'party' in request.data:
            c.party = (request.data.get('party') or '').strip()
        if 'bio' in request.data:
            c.bio = (request.data.get('bio') or '').strip()
        if 'color' in request.data:
            c.color = (request.data.get('color') or '#2563EB').strip()
        if 'position' in request.data and request.data.get('position') != '':
            c.position = int(request.data.get('position'))
        if 'is_active' in request.data:
            c.is_active = str(request.data.get('is_active')).lower() not in ('false', '0', 'no')

        remove_photo = str(request.data.get('remove_photo', 'false')).lower() in ('true', '1', 'yes')
        if remove_photo:
            c.photo_data = ''
            if c.photo:
                try:
                    c.photo.delete(save=False)
                except Exception:
                    pass
                c.photo = None

        photo = request.FILES.get('photo')
        if photo:
            try:
                processed = validate_and_resize_candidate_photo(photo)
                c.photo_data = file_to_data_url(processed)
                if c.photo:
                    try:
                        c.photo.delete(save=False)
                    except Exception:
                        pass
                    c.photo = None
            except DjangoValidationError as exc:
                return Response({'error': exc.message}, status=status.HTTP_400_BAD_REQUEST)

        c.save()
        log_audit(
            actor=request.user,
            action='CANDIDATE_UPDATED',
            details={'candidate_id': c.id, 'full_name': c.full_name},
            request=request,
        )
        broadcast_results_update()
        return Response({'candidate': CandidateSerializer(c).data})

    def put(self, request, pk):
        return self.patch(request, pk)

    def delete(self, request, pk):
        c = self._get_obj(pk)
        if not c:
            return Response({'error': 'Musharaxa lama helin.'}, status=status.HTTP_404_NOT_FOUND)
        vote_count = c.votes.count()
        name = c.full_name
        if c.photo:
            c.photo.delete(save=False)
        c.delete()
        log_audit(
            actor=request.user,
            action='CANDIDATE_DELETED',
            details={'candidate_id': pk, 'full_name': name, 'votes_deleted': vote_count},
            request=request,
        )
        broadcast_results_update()
        return Response({'ok': True, 'deleted_votes': vote_count})


class AdminVoterListCreateAPIView(APIView):
    permission_classes = [IsDashboardEditor]

    def get(self, request):
        qs = Voter.objects.select_related('location').order_by('voter_id')
        q = (request.query_params.get('q') or '').strip()
        location_id = request.query_params.get('location_id')
        status_filter = request.query_params.get('status')

        if q:
            qs = qs.filter(Q(voter_id__icontains=q) | Q(full_name__icontains=q) | Q(phone__icontains=q))
        if location_id:
            qs = qs.filter(location_id=location_id)
        if status_filter == 'voted':
            qs = qs.filter(has_voted=True)
        elif status_filter == 'waiting':
            qs = qs.filter(has_voted=False, is_blocked=False)
        elif status_filter == 'blocked':
            qs = qs.filter(is_blocked=True)

        return Response({'voters': VoterAdminSerializer(qs, many=True).data})

    def post(self, request):
        full_name = (request.data.get('full_name') or '').strip()
        location_id = request.data.get('location_id')
        raw_pin = (request.data.get('pin') or '').strip() or None
        phone = (request.data.get('phone') or '').strip() or None

        try:
            location = Location.objects.get(pk=location_id)
        except Location.DoesNotExist:
            return Response({'error': 'Goobta codaynta lama helin.'}, status=status.HTTP_400_BAD_REQUEST)

        if phone and Voter.objects.filter(phone=phone).exists():
            return Response({'error': 'Lambarkan telefoonka horey ayaa loo diiwaangeliyay.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            voter, plain_pin = create_voter_account(
                full_name=full_name,
                location=location,
                raw_pin=raw_pin,
                phone=phone,
                registered_via=Voter.RegisteredVia.ADMIN,
            )
        except ValueError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        log_audit(
            actor=request.user,
            action='VOTER_CREATED',
            details={'voter_id': voter.voter_id, 'location': location.name},
            request=request,
        )
        broadcast_results_update()
        return Response(
            {
                'voter': VoterAdminSerializer(voter).data,
                'plain_pin': plain_pin,  # Shown ONCE to admin upon creation
            },
            status=status.HTTP_201_CREATED,
        )


class AdminVoterDetailAPIView(APIView):
    permission_classes = [IsDashboardEditor]

    def patch(self, request, pk):
        voter = Voter.objects.filter(pk=pk).first()
        if not voter:
            return Response({'error': 'Codeeyaha lama helin.'}, status=status.HTTP_404_NOT_FOUND)
        if 'full_name' in request.data:
            voter.full_name = (request.data.get('full_name') or '').strip() or voter.full_name
        if 'location_id' in request.data:
            loc = Location.objects.filter(pk=request.data.get('location_id')).first()
            if loc:
                voter.location = loc
        if 'is_blocked' in request.data:
            voter.is_blocked = bool(request.data.get('is_blocked'))
        voter.save()
        log_audit(actor=request.user, action='VOTER_UPDATED', details={'voter_id': voter.voter_id}, request=request)
        broadcast_results_update()
        return Response({'voter': VoterAdminSerializer(voter).data})

    def delete(self, request, pk):
        voter = Voter.objects.filter(pk=pk).first()
        if not voter:
            return Response({'error': 'Codeeyaha lama helin.'}, status=status.HTTP_404_NOT_FOUND)
        vid = voter.voter_id
        user = voter.user
        voter.delete()
        user.delete()
        log_audit(actor=request.user, action='VOTER_DELETED', details={'voter_id': vid}, request=request)
        broadcast_results_update()
        return Response({'ok': True})


class AdminVoterResetPinAPIView(APIView):
    permission_classes = [IsDashboardEditor]

    def post(self, request, pk):
        voter = Voter.objects.filter(pk=pk).first()
        if not voter:
            return Response({'error': 'Codeeyaha lama helin.'}, status=status.HTTP_404_NOT_FOUND)
        custom_pin = (request.data.get('pin') or '').strip()
        if custom_pin:
            if not validate_pin_format(custom_pin):
                return Response({'error': 'PIN-ku waa inuu ahaadaa 4 ilaa 6 lambar.'}, status=status.HTTP_400_BAD_REQUEST)
            new_pin = custom_pin
        else:
            new_pin = generate_random_pin(4)

        voter.set_pin(new_pin)
        voter.failed_attempts = 0
        voter.locked_until = None
        voter.save(update_fields=['pin_hash', 'failed_attempts', 'locked_until'])
        log_audit(actor=request.user, action='VOTER_PIN_RESET', details={'voter_id': voter.voter_id}, request=request)
        return Response({'ok': True, 'voter_id': voter.voter_id, 'plain_pin': new_pin})


class AdminVoterToggleBlockAPIView(APIView):
    permission_classes = [IsDashboardEditor]

    def post(self, request, pk):
        voter = Voter.objects.filter(pk=pk).first()
        if not voter:
            return Response({'error': 'Codeeyaha lama helin.'}, status=status.HTTP_404_NOT_FOUND)
        voter.is_blocked = not voter.is_blocked
        voter.save(update_fields=['is_blocked'])
        log_audit(
            actor=request.user,
            action='VOTER_BLOCK_TOGGLED',
            details={'voter_id': voter.voter_id, 'is_blocked': voter.is_blocked},
            request=request,
        )
        broadcast_results_update()
        return Response({'ok': True, 'is_blocked': voter.is_blocked, 'voter': VoterAdminSerializer(voter).data})


class AdminVoterImportAPIView(APIView):
    permission_classes = [IsDashboardEditor]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        upload = request.FILES.get('file')
        if not upload:
            return Response({'error': 'Fadlan soo geli fayl CSV ama Excel (.xlsx) ah.'}, status=status.HTTP_400_BAD_REQUEST)

        filename = (upload.name or '').lower()
        rows = []
        try:
            if filename.endswith('.xlsx'):
                wb = load_workbook(upload, read_only=True)
                ws = wb.active
                headers = []
                for idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if idx == 0:
                        headers = [str(c or '').strip().lower() for c in row]
                        continue
                    if not any(row):
                        continue
                    row_dict = {headers[i]: (str(row[i]).strip() if row[i] is not None else '') for i in range(min(len(headers), len(row)))}
                    rows.append(row_dict)
            else:
                raw_bytes = upload.read()
                text = raw_bytes.decode('utf-8-sig', errors='replace')
                reader = csv.DictReader(io.StringIO(text))
                for r in reader:
                    rows.append({(k or '').strip().lower(): (v or '').strip() for k, v in r.items()})
        except Exception as exc:
            return Response({'error': f'Faylka lama akhrin karo: {exc}'}, status=status.HTTP_400_BAD_REQUEST)

        locations_by_name = {loc.name.lower(): loc for loc in Location.objects.all()}
        default_loc = Location.objects.first()
        created_credentials = []
        errors = []

        for idx, r in enumerate(rows, start=2):
            name = r.get('full_name') or r.get('magac') or r.get('name') or ''
            loc_name = r.get('location') or r.get('goob') or ''
            phone = r.get('phone') or r.get('telefoon') or None
            if not name:
                errors.append(f'Safka {idx}: Magac ma jiro.')
                continue
            loc = locations_by_name.get(loc_name.lower()) if loc_name else default_loc
            if not loc:
                errors.append(f'Safka {idx}: Goobta "{loc_name}" lama helin.')
                continue
            if phone and Voter.objects.filter(phone=phone).exists():
                errors.append(f'Safka {idx}: Telefoonka "{phone}" horey ayuu u jiraa.')
                continue

            voter, pin = create_voter_account(
                full_name=name,
                location=loc,
                raw_pin=None,
                phone=phone,
                registered_via=Voter.RegisteredVia.ADMIN,
            )
            created_credentials.append({
                'voter_id': voter.voter_id,
                'full_name': voter.full_name,
                'location': loc.name,
                'phone': voter.phone or '',
                'pin': pin,
            })

        log_audit(
            actor=request.user,
            action='VOTERS_BULK_IMPORTED',
            details={'imported_count': len(created_credentials), 'errors_count': len(errors)},
            request=request,
        )
        broadcast_results_update()

        csv_buf = io.StringIO()
        csv_buf.write('\ufeff')
        writer = csv.writer(csv_buf)
        writer.writerow(['voter_id', 'full_name', 'location', 'phone', 'pin'])
        for item in created_credentials:
            writer.writerow([item['voter_id'], item['full_name'], item['location'], item['phone'], item['pin']])

        return Response({
            'ok': True,
            'imported_count': len(created_credentials),
            'created': created_credentials,
            'errors': errors,
            'credentials_csv': csv_buf.getvalue(),
        })


class AdminLocationListCreateAPIView(APIView):
    permission_classes = [IsDashboardEditor]

    def get(self, request):
        payload = compute_results_payload(include_notifications=False)
        return Response({'locations': payload['locations']})

    def post(self, request):
        name = (request.data.get('name') or '').strip()
        region = (request.data.get('region') or '').strip() or name
        lat = request.data.get('latitude')
        lng = request.data.get('longitude')
        loc_status = request.data.get('status', Location.Status.ACTIVE)

        if not name:
            return Response({'error': 'Magaca goobta waa qasab.'}, status=status.HTTP_400_BAD_REQUEST)
        if Location.objects.filter(name__iexact=name).exists():
            return Response({'error': 'Goob magacan leh horey ayay u jirtaa.'}, status=status.HTTP_400_BAD_REQUEST)

        loc = Location.objects.create(
            name=name,
            region=region,
            latitude=lat if lat not in ('', None) else None,
            longitude=lng if lng not in ('', None) else None,
            status=loc_status if loc_status in Location.Status.values else Location.Status.ACTIVE,
        )
        log_audit(actor=request.user, action='LOCATION_CREATED', details={'name': loc.name}, request=request)
        broadcast_results_update()
        return Response({'location': LocationSerializer(loc).data}, status=status.HTTP_201_CREATED)


class AdminLocationDetailAPIView(APIView):
    permission_classes = [IsDashboardEditor]

    def patch(self, request, pk):
        loc = Location.objects.filter(pk=pk).first()
        if not loc:
            return Response({'error': 'Goobta lama helin.'}, status=status.HTTP_404_NOT_FOUND)

        if 'name' in request.data:
            loc.name = (request.data.get('name') or '').strip() or loc.name
        if 'region' in request.data:
            loc.region = (request.data.get('region') or '').strip() or loc.region
        if 'latitude' in request.data:
            val = request.data.get('latitude')
            loc.latitude = val if val not in ('', None) else None
        if 'longitude' in request.data:
            val = request.data.get('longitude')
            loc.longitude = val if val not in ('', None) else None
        if 'status' in request.data:
            st = request.data.get('status')
            if st in Location.Status.values:
                loc.status = st

        loc.save()
        log_audit(
            actor=request.user,
            action='LOCATION_UPDATED',
            details={'location_id': loc.id, 'name': loc.name, 'status': loc.status},
            request=request,
        )
        broadcast_results_update()
        return Response({'location': LocationSerializer(loc).data})

    def put(self, request, pk):
        return self.patch(request, pk)

    def delete(self, request, pk):
        loc = Location.objects.filter(pk=pk).first()
        if not loc:
            return Response({'error': 'Goobta lama helin.'}, status=status.HTTP_404_NOT_FOUND)
        if loc.voters.exists() or loc.votes.exists():
            return Response(
                {'error': 'Goobtan lagama tirtiri karo sababtoo ah waxaa ku jira codeeyayaal ama codad. Xaaladdeeda ka dhig CLOSED.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        name = loc.name
        loc.delete()
        log_audit(actor=request.user, action='LOCATION_DELETED', details={'name': name}, request=request)
        broadcast_results_update()
        return Response({'ok': True})


class AdminElectionControlAPIView(APIView):
    permission_classes = [IsDashboardEditor]

    def post(self, request, action_name):
        setting = ElectionSetting.get_solo()

        if action_name == 'pause':
            if setting.state == ElectionSetting.State.CLOSED:
                return Response({'error': 'Doorashada waa la xidhay, dib looma joojin karo.'}, status=status.HTTP_400_BAD_REQUEST)
            setting.state = ElectionSetting.State.PAUSED
            setting.updated_by = request.user
            setting.save()
            log_audit(actor=request.user, action='ELECTION_PAUSED', request=request)
            create_notification('Codaynta waa la joojiyay', f'{request.user.username} ayaa si ku meel gaar ah u joojiyay codaynta.', Notification.Type.WARNING)

        elif action_name == 'resume':
            if setting.state == ElectionSetting.State.CLOSED:
                return Response({'error': 'Doorashada si rasmi ah ayaa loo xidhay.'}, status=status.HTTP_400_BAD_REQUEST)
            setting.state = ElectionSetting.State.OPEN
            setting.updated_by = request.user
            setting.save()
            log_audit(actor=request.user, action='ELECTION_RESUMED', request=request)
            create_notification('Codaynta waa la sii waday', f'{request.user.username} ayaa dib u furay codaynta.', Notification.Type.SUCCESS)

        elif action_name == 'close':
            setting.state = ElectionSetting.State.CLOSED
            setting.updated_by = request.user
            setting.save()
            log_audit(actor=request.user, action='ELECTION_OFFICIALLY_CLOSED', request=request)
            create_notification('Codaynta si rasmi ah ayaa loo xidhay', f'{request.user.username} ayaa si rasmi ah u xidhay doorashada.', Notification.Type.INFO)

        elif action_name == 'settings':
            if 'name' in request.data and (request.data.get('name') or '').strip():
                setting.name = request.data.get('name').strip()
            if 'start_at' in request.data and request.data.get('start_at'):
                dt = parse_datetime(str(request.data.get('start_at')))
                if dt is None:
                    try:
                        dt = datetime.fromisoformat(str(request.data.get('start_at')))
                    except ValueError:
                        return Response({'error': 'Waqtiga bilowga sax ma aha.'}, status=status.HTTP_400_BAD_REQUEST)
                if timezone.is_naive(dt):
                    dt = timezone.make_aware(dt, timezone.get_current_timezone())
                setting.start_at = dt
            if 'end_at' in request.data and request.data.get('end_at'):
                dt = parse_datetime(str(request.data.get('end_at')))
                if dt is None:
                    try:
                        dt = datetime.fromisoformat(str(request.data.get('end_at')))
                    except ValueError:
                        return Response({'error': 'Waqtiga dhammaadka sax ma aha.'}, status=status.HTTP_400_BAD_REQUEST)
                if timezone.is_naive(dt):
                    dt = timezone.make_aware(dt, timezone.get_current_timezone())
                setting.end_at = dt
            if setting.end_at <= setting.start_at:
                return Response({'error': 'Waqtiga dhammaadka waa inuu ka dambeeyaa waqtiga bilowga.'}, status=status.HTTP_400_BAD_REQUEST)

            if 'allow_self_registration' in request.data:
                setting.allow_self_registration = bool(request.data.get('allow_self_registration'))
            if 'show_public_results' in request.data:
                setting.show_public_results = bool(request.data.get('show_public_results'))
            if 'state' in request.data and request.data.get('state') in ElectionSetting.State.values:
                setting.state = request.data.get('state')

            setting.updated_by = request.user
            setting.save()
            log_audit(
                actor=request.user,
                action='ELECTION_SETTINGS_UPDATED',
                details={
                    'name': setting.name,
                    'allow_self_registration': setting.allow_self_registration,
                    'show_public_results': setting.show_public_results,
                },
                request=request,
            )
            create_notification('Dejinta doorashada waa la cusboonaysiiyay', f'{request.user.username} ayaa wax ka beddelay dejinta doorashada.', Notification.Type.INFO)
        else:
            return Response({'error': 'Ficilkan ma jiro.'}, status=status.HTTP_404_NOT_FOUND)

        broadcast_results_update()
        return Response({'ok': True, 'results': compute_results_payload(include_notifications=True)})


class AdminExportAPIView(APIView):
    permission_classes = [IsDashboardViewer]

    def get(self, request, fmt):
        fmt = (fmt or '').lower()
        payload = compute_results_payload(include_notifications=False)
        log_audit(actor=request.user, action='REPORT_EXPORTED', details={'format': fmt}, request=request)
        if fmt == 'pdf':
            return export_results_pdf(payload)
        if fmt == 'xlsx':
            return export_results_xlsx(payload)
        if fmt == 'csv':
            return export_results_csv(payload)
        return Response({'error': 'Nooca warbixinta lama taageero (pdf, xlsx, csv).'}, status=status.HTTP_400_BAD_REQUEST)


class AdminAuditLogAPIView(APIView):
    permission_classes = [IsDashboardViewer]

    def get(self, request):
        qs = AuditLog.objects.select_related('actor').all()
        q = (request.query_params.get('q') or '').strip()
        action = (request.query_params.get('action') or '').strip()
        if q:
            qs = qs.filter(Q(action__icontains=q) | Q(actor__username__icontains=q) | Q(ip__icontains=q))
        if action:
            qs = qs.filter(action=action)
        return Response({'logs': AuditLogSerializer(qs[:200], many=True).data})


class AdminNotificationsAPIView(APIView):
    permission_classes = [IsDashboardViewer]

    def get(self, request):
        notifs = Notification.objects.all()[:50]
        return Response({
            'notifications': NotificationSerializer(notifs, many=True).data,
            'unread': Notification.objects.filter(is_read=False).count(),
        })

    def post(self, request):
        Notification.objects.filter(is_read=False).update(is_read=True)
        return Response({'ok': True})


class AdminBackupsAPIView(APIView):
    permission_classes = [IsDashboardEditor]

    def get(self, request):
        backups = BackupLog.objects.all()[:30]
        return Response({'backups': BackupLogSerializer(backups, many=True).data})

    def post(self, request):
        try:
            backup = run_database_backup(actor=request.user)
            return Response({'ok': True, 'backup': BackupLogSerializer(backup).data}, status=status.HTTP_201_CREATED)
        except Exception as exc:
            return Response({'error': str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
