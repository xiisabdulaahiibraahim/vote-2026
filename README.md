# Doorasho Online (Online Voting System)

Nidaam dhamaystiran oo doorasho online ah oo ku dhisan **Django 5 + MySQL 8 + Django Channels (WebSocket) + Celery + Redis + Tailwind CSS + Alpine.js + Chart.js + Leaflet.js**.

## Tilmaamaha Muhiimka ah
- **Codeeyaha UI (`/`)**: Bogga hore (countdown timer, xaaladda doorashada, musharaxiinta), gelitaan ID (`V001...`) + PIN (la hash gareeyay Argon2), is-diiwaangelin otomaatig ah, bogga codaynta (cards responsive ah + confirmation bottom-sheet mobile), fariinta guusha, iyo natiijada dadweynaha marka doorashadu xidhanto.
- **Admin Dashboard (`/admin-panel/`)**: Natiijada Live (WebSocket + 2s polling fallback), kala sarayn & calaamadda **Hoggaamiye** / **Isle'eg**, Chart.js (Donut, Bar, Line), Khariidad Leaflet.js + OpenStreetMap, maaraynta musharaxiinta (400x400 auto-resize), maaraynta codeeyayaasha + CSV/Excel import/export, goobaha, xakamaynta doorashada, warbixino (PDF, Excel, CSV, Print), Backup otomaatig ah, iyo Audit Log.
- **Sirta Codka & Amniga**: `Vote` table wax xiriir ah kuma laha `Voter`. Hal qof = hal cod oo ku xidhan `transaction.atomic()` + `select_for_update()`.

## Qaab-dhismeedka Mashruuca
```
config/      # Settings, ASGI/WebSocket, Celery, URLs
core/        # Location, AuditLog, Notification, BackupLog, security, i18n, backups
accounts/    # Voter, AdminProfile (2FA), RBAC (Super Admin, Admin, Observer)
voting/      # Candidate, Vote, ElectionSetting, atomic voting, seed_demo, UI views
dashboard/   # WebSocket consumer, PDF/Excel/CSV exports, admin panel views
api/         # DRF REST API endpoints
templates/   # Responsive Somali/English templates (Dark/Light mode)
static/      # CSS & Dashboard JS
tests/       # Unit & concurrency tests
```

## 1. Rakibaadda Maxalliga ah (Local Setup)

### Diyaarinta `.env`
Koobiyeey `.env.example` oo u bixi `.env`:
```bash
cp .env.example .env
```
- **MySQL 8 (Production / Standard):** Hubi in `USE_SQLITE=False` oo ku qor xogta MySQL (`DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`).
- **Tijaabo maxalli ah bilaa MySQL/Redis:** Waxaad `.env` ku qori kartaa `USE_SQLITE=True` iyo `USE_REDIS_CHANNELS=False`.

### Rakibaadda Xirmooyinka, Migrations & Seed Demo
```bash
python -m venv venv
# Windows: venv\Scripts\activate  |  Linux/macOS: source venv/bin/activate
pip install -r requirements.txt

python manage.py makemigrations core accounts voting dashboard api
python manage.py migrate
python manage.py seed_demo
```

### Kicinta Server-ka
```bash
# Iyadoo leh ASGI / WebSocket support (Daphne):
daphne -b 0.0.0.0 -p 8000 config.asgi:application
```
Ama development server:
```bash
python manage.py runserver
```

## 2. Ku Kicinta Docker Compose (MySQL 8 + Redis + Celery + Nginx)
```bash
cp .env.example .env
# Beddel SECRET_KEY, VOTE_HASH_SECRET, iyo password-yada .env gudihiisa
docker compose up --build -d
docker compose exec web python manage.py seed_demo
```
Web-ku wuxuu ku shaqayn doonaa `http://localhost` (Nginx -> Daphne ASGI + WebSocket).

## 3. Sida loo Beddelo Password-ka Admin & PIN-ka Codeeyaha
- **Super Admin (Seeded):** `admin` / `admin123` (gal `/admin-panel/login/`). Si aad u beddesho password-ka:
  ```bash
  python manage.py changepassword admin
  ```
- **2FA/TOTP:** Gudaha `/admin-panel/` taabo **2FA** dhanka sare si aad u shiddo Google Authenticator.
- **PIN-ka Codeeyaha:** Gudaha Admin Dashboard -> tab-ka **Codeeyayaasha** -> taabo **PIN cusub** codeeye kasta agtiisa. PIN-ka cusub mar keliya ayaa la tusaa kadibna Argon2 ayaa lagu kaydiyaa.

## 4. Hubinta Tests-ka
```bash
python manage.py test tests
```
Waxaa ku jira tests-ka: cod laba-jeer diidmada, goob la joojiyay, waqti dhammaaday, isle'eg (`Hoggaamiye`/`Isle'eg`), concurrency test (laba codad isku mar ah), iyo amniga sirta codka.
