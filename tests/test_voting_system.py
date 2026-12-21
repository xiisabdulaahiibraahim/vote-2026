import io
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from PIL import Image
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import Voter
from accounts.services import (
    ROLE_ADMIN,
    ROLE_OBSERVER,
    ROLE_SUPER_ADMIN,
    VoterAuthError,
    authenticate_voter,
    create_voter_account,
    ensure_admin_groups,
    generate_next_voter_id,
)
from core.models import AuditLog, Location
from voting.models import Candidate, ElectionSetting, Vote, validate_and_resize_candidate_photo
from voting.services import VoteCastError, cast_vote_atomic, compute_results_payload

User = get_user_model()


class VotingSystemUnitTests(TestCase):
    def setUp(self):
        ensure_admin_groups()
        now = timezone.now()
        self.setting = ElectionSetting.objects.create(
            pk=1,
            name='Doorashada Tijaabada',
            start_at=now - timedelta(hours=1),
            end_at=now + timedelta(hours=5),
            state=ElectionSetting.State.OPEN,
            allow_self_registration=True,
            show_public_results=False,
        )
        self.loc_active = Location.objects.create(name='Muqdisho', region='Banaadir', status=Location.Status.ACTIVE)
        self.loc_suspended = Location.objects.create(name='Garoowe', region='Nugaal', status=Location.Status.SUSPENDED)
        self.c1 = Candidate.objects.create(full_name='Axmed Cali', party='Horumar', color='#2563EB', position=1)
        self.c2 = Candidate.objects.create(full_name='Hodan Nuur', party='Isbeddel', color='#D97706', position=2)
        self.voter1, self.pin1 = create_voter_account('Yaasiin Cabdi', self.loc_active, raw_pin='4821')
        self.voter2, self.pin2 = create_voter_account('Xaliimo Faarax', self.loc_active, raw_pin='9314')

    def test_vote_secrecy_has_no_voter_fk(self):
        field_names = [f.name for f in Vote._meta.get_fields()]
        self.assertNotIn('voter', field_names)
        self.assertNotIn('user', field_names)

    def test_voter_id_increments_from_max_not_count(self):
        self.assertEqual(self.voter1.voter_id, 'V001')
        self.assertEqual(self.voter2.voter_id, 'V002')
        # Delete V001 -> count becomes 1, next ID must STILL be V003!
        self.voter1.delete()
        self.assertEqual(generate_next_voter_id(), 'V003')

    def test_prevent_double_vote(self):
        cast_vote_atomic(self.voter1.pk, self.c1.pk)
        self.voter1.refresh_from_db()
        self.assertTrue(self.voter1.has_voted)
        self.assertEqual(Vote.objects.count(), 1)

        with self.assertRaises(VoteCastError) as ctx:
            cast_vote_atomic(self.voter1.pk, self.c2.pk)
        self.assertEqual(ctx.exception.code, 'ALREADY_VOTED')
        self.assertEqual(Vote.objects.count(), 1)

    def test_suspended_location_blocked_from_voting_and_login(self):
        voter_susp, pin_susp = create_voter_account('Cali Geele', self.loc_suspended, raw_pin='7722')
        with self.assertRaises(VoterAuthError) as auth_ctx:
            authenticate_voter(voter_susp.voter_id, pin_susp)
        self.assertEqual(auth_ctx.exception.code, 'LOCATION_SUSPENDED')

        with self.assertRaises(VoteCastError) as vote_ctx:
            cast_vote_atomic(voter_susp.pk, self.c1.pk)
        self.assertEqual(vote_ctx.exception.code, 'LOCATION_SUSPENDED')

    def test_expired_election_auto_closes_and_rejects_vote(self):
        self.setting.end_at = timezone.now() - timedelta(minutes=1)
        self.setting.save()

        with self.assertRaises(VoteCastError) as ctx:
            cast_vote_atomic(self.voter1.pk, self.c1.pk)
        self.assertEqual(ctx.exception.code, 'CLOSED')

        self.setting.refresh_from_db()
        self.assertEqual(self.setting.state, ElectionSetting.State.CLOSED)

    def test_tie_logic_marks_all_top_candidates_as_hoggaamiye(self):
        cast_vote_atomic(self.voter1.pk, self.c1.pk)
        cast_vote_atomic(self.voter2.pk, self.c2.pk)

        c3 = Candidate.objects.create(full_name='Faadumo Yuusuf', party='Midnimo', position=3)
        payload = compute_results_payload()

        self.assertTrue(payload['is_tie'])
        self.assertIn("Isle'eg:", payload['outcome_label'])
        self.assertIn('Axmed Cali', payload['outcome_label'])
        self.assertIn('Hodan Nuur', payload['outcome_label'])

        leaders_map = {c['id']: c['is_leader'] for c in payload['candidates']}
        self.assertTrue(leaders_map[self.c1.id])
        self.assertTrue(leaders_map[self.c2.id])
        self.assertFalse(leaders_map[c3.id])

    def test_rate_limit_locks_after_5_failed_attempts(self):
        for _ in range(4):
            with self.assertRaises(VoterAuthError) as ctx:
                authenticate_voter(self.voter1.voter_id, '0000')
            self.assertEqual(ctx.exception.code, 'INVALID_CREDENTIALS')

        with self.assertRaises(VoterAuthError) as ctx5:
            authenticate_voter(self.voter1.voter_id, '0000')
        self.assertEqual(ctx5.exception.code, 'LOCKED')

        # Even valid PIN is now locked for 15 minutes
        with self.assertRaises(VoterAuthError) as ctx_locked:
            authenticate_voter(self.voter1.voter_id, self.pin1)
        self.assertEqual(ctx_locked.exception.code, 'LOCKED')

    def test_candidate_image_validation_and_400x400_resize(self):
        buf = io.BytesIO()
        Image.new('RGB', (800, 500), color=(37, 99, 235)).save(buf, format='JPEG')
        buf.seek(0)
        upload = SimpleUploadedFile('test.jpg', buf.read(), content_type='image/jpeg')
        processed = validate_and_resize_candidate_photo(upload)
        img = Image.open(processed)
        self.assertEqual(img.size, (400, 400))

    def test_observer_cannot_mutate_and_admin_cannot_delete_audit_log(self):
        obs = User.objects.create_user(username='obs1', password='password123')
        obs.groups.add(Group.objects.get(name=ROLE_OBSERVER))

        client = APIClient()
        client.force_authenticate(user=obs)
        resp_get = client.get('/api/admin/results')
        self.assertEqual(resp_get.status_code, 200)

        resp_post = client.post('/api/admin/election/pause')
        self.assertEqual(resp_post.status_code, 403)

        # AuditLog delete is not exposed via API
        resp_del = client.delete('/api/admin/audit-logs')
        self.assertEqual(resp_del.status_code, 405)

    def test_seed_demo_command(self):
        Voter.objects.all().delete()
        Candidate.objects.all().delete()
        Location.objects.all().delete()
        call_command('seed_demo')
        self.assertEqual(Candidate.objects.count(), 5)
        self.assertEqual(Voter.objects.count(), 20)
        self.assertEqual(Location.objects.count(), 4)
        self.assertTrue(User.objects.filter(username='admin').exists())
        # Ensure all voters have distinct PIN hashes (not identical PINs)
        pin_hashes = set(Voter.objects.values_list('pin_hash', flat=True))
        self.assertEqual(len(pin_hashes), 20)


class ConcurrencyVotingTests(TransactionTestCase):
    def setUp(self):
        now = timezone.now()
        self.setting = ElectionSetting.objects.create(
            pk=1,
            name='Concurrency Test',
            start_at=now - timedelta(hours=1),
            end_at=now + timedelta(hours=2),
            state=ElectionSetting.State.OPEN,
        )
        self.loc = Location.objects.create(name='Muqdisho', region='Banaadir', status=Location.Status.ACTIVE)
        self.c1 = Candidate.objects.create(full_name='Musharax 1', party='P1')
        self.c2 = Candidate.objects.create(full_name='Musharax 2', party='P2')
        self.voter, _ = create_voter_account('Codeeye Tijaabo', self.loc, raw_pin='5544')

    def test_concurrent_double_vote_only_allows_one_vote(self):
        def attempt_vote(cand_id):
            close_old_connections()
            try:
                cast_vote_atomic(self.voter.pk, cand_id)
                return 'OK'
            except VoteCastError as exc:
                return exc.code
            except Exception as exc:
                return f'ERR:{type(exc).__name__}'
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt_vote, [self.c1.pk, self.c2.pk]))

        self.assertEqual(results.count('OK'), 1, f'Expected exactly 1 OK vote, got {results}')
        self.assertEqual(Vote.objects.count(), 1)
        self.voter.refresh_from_db()
        self.assertTrue(self.voter.has_voted)
