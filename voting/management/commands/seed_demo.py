from datetime import timedelta
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import Voter
from accounts.services import (
    ROLE_SUPER_ADMIN,
    create_voter_account,
    ensure_admin_groups,
    generate_random_pin,
)
from core.models import Location
from voting.models import Candidate, ElectionSetting

User = get_user_model()

DEMO_LOCATIONS = [
    {'name': 'Muqdisho', 'region': 'Banaadir', 'latitude': '2.046900', 'longitude': '45.318200'},
    {'name': 'Hargeysa', 'region': 'Maroodi Jeex', 'latitude': '9.560000', 'longitude': '44.065000'},
    {'name': 'Garoowe', 'region': 'Nugaal', 'latitude': '8.402100', 'longitude': '48.484500'},
    {'name': 'Baydhabo', 'region': 'Baay', 'latitude': '3.113800', 'longitude': '43.649800'},
]

DEMO_CANDIDATES = [
    {
        'full_name': 'Axmed Cali Xasan',
        'party': 'Xisbiga Horumarka',
        'bio': 'Waxbarasho bilaash ah iyo shaqo abuur dhalinyarada.',
        'color': '#2563EB',
        'position': 1,
    },
    {
        'full_name': 'Hodan Maxamed Nuur',
        'party': 'Isbeddel Cusub',
        'bio': 'Caafimaad u dhow bulshada iyo hormarinta haweenka.',
        'color': '#D97706',
        'position': 2,
    },
    {
        'full_name': 'Cabdiraxmaan Faarax',
        'party': 'Mustaqbalka',
        'bio': 'Dhisidda waddooyinka iyo korontada.',
        'color': '#059669',
        'position': 3,
    },
    {
        'full_name': 'Faadumo Yuusuf',
        'party': 'Midnimo',
        'bio': 'Amniga, nabadda iyo ganacsiga yaryar.',
        'color': '#DC2626',
        'position': 4,
    },
    {
        'full_name': 'Maxamuud Warsame',
        'party': 'Beeraha Hormara',
        'bio': 'Beeraha, xoolaha iyo kalluumeysiga casriga ah.',
        'color': '#7C3AED',
        'position': 5,
    },
]

DEMO_VOTER_NAMES = [
    'Yaasiin Cabdi Warsame',
    'Xaliimo Maxamed Faarax',
    'Cabdullaahi Nuur Cali',
    'Aamino Xasan Maxamuud',
    'Maxamed Yuusuf Cabdi',
    'Fartuun Cumar Axmed',
    'Ibraahim Cabdiqaadir Geele',
    'Sacdiyo Jaamac Warsame',
    'Cismaan Maxamed Diiriye',
    'Nasteexo Cabdiraxmaan Cali',
    'Cabdirashiid Xuseen Shire',
    'Maryan Axmed Bootaan',
    'Guuleed Maxamuud Xirsi',
    'Sahro Cismaan Ciise',
    'Bashiir Faarax Cabdi',
    'Hibo Maxamed Guuleed',
    'Siciid Cabdi Xasan',
    'Khadra Yuusuf Maxamed',
    'Liibaan Axmed Cali',
    'Deeqa Cabdirisaaq Nuur',
]


class Command(BaseCommand):
    help = 'Seed demo data: 1 Super Admin, 4 locations, 5 candidates, 20 voters with unique PINs, and election settings.'

    def handle(self, *args, **options):
        ensure_admin_groups()

        # 1. Super Admin (admin / admin123)
        super_group = Group.objects.get(name=ROLE_SUPER_ADMIN)
        admin_user, created = User.objects.get_or_create(
            username='admin',
            defaults={'is_staff': True, 'is_superuser': True, 'email': 'admin@doorasho.local'},
        )
        if created:
            admin_user.set_password('admin123')
            admin_user.save()
            self.stdout.write(self.style.WARNING('Super Admin created: admin / admin123 (Fadlan beddel password-ka!)'))
        admin_user.groups.add(super_group)

        # 2. ElectionSetting
        now = timezone.now()
        setting, s_created = ElectionSetting.objects.get_or_create(
            pk=1,
            defaults={
                'name': 'Doorashada Guud 2026',
                'start_at': now - timedelta(hours=1),
                'end_at': now + timedelta(days=2),
                'state': ElectionSetting.State.OPEN,
                'allow_self_registration': True,
                'show_public_results': False,
                'updated_by': admin_user,
            },
        )
        if not s_created and setting.state == ElectionSetting.State.CLOSED:
            setting.start_at = now - timedelta(hours=1)
            setting.end_at = now + timedelta(days=2)
            setting.state = ElectionSetting.State.OPEN
            setting.save()

        # 3. Locations
        locations = []
        for loc_data in DEMO_LOCATIONS:
            loc, _ = Location.objects.get_or_create(
                name=loc_data['name'],
                defaults={
                    'region': loc_data['region'],
                    'latitude': loc_data['latitude'],
                    'longitude': loc_data['longitude'],
                    'status': Location.Status.ACTIVE,
                },
            )
            locations.append(loc)

        # 4. Candidates (5)
        for c_data in DEMO_CANDIDATES:
            Candidate.objects.get_or_create(
                full_name=c_data['full_name'],
                defaults={
                    'party': c_data['party'],
                    'bio': c_data['bio'],
                    'color': c_data['color'],
                    'position': c_data['position'],
                    'is_active': True,
                },
            )

        # 5. Voters (20, each with a DISTINCT random PIN)
        existing_count = Voter.objects.count()
        needed = max(0, 20 - existing_count)
        used_pins = set()
        created_rows = []
        for i in range(needed):
            idx = existing_count + i
            name = DEMO_VOTER_NAMES[idx % len(DEMO_VOTER_NAMES)]
            loc = locations[idx % len(locations)]
            pin = generate_random_pin(4)
            while pin in used_pins:
                pin = generate_random_pin(4)
            used_pins.add(pin)
            voter, final_pin = create_voter_account(
                full_name=name,
                location=loc,
                raw_pin=pin,
                registered_via=Voter.RegisteredVia.ADMIN,
            )
            created_rows.append((voter.voter_id, voter.full_name, loc.name, final_pin))

        self.stdout.write(self.style.SUCCESS(
            f'Seed complete: {Location.objects.count()} locations, {Candidate.objects.count()} candidates, {Voter.objects.count()} voters.'
        ))
        if created_rows:
            self.stdout.write('--- Codeeyayaasha Cusub (ID | Goob | PIN) ---')
            for vid, vname, loc_name, pin in created_rows:
                self.stdout.write(f'{vid} | {vname} | {loc_name} | PIN: {pin}')
