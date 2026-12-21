import os
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
try:
    from celery import shared_task
except ImportError:
    def shared_task(fn):
        return fn
from django.conf import settings
from django.utils import timezone

from .models import BackupLog
from .security import create_notification, log_audit


def run_database_backup(actor=None) -> BackupLog:
    """Execute MySQL dump (or SQLite copy in local dev), log it, and prune >14 days."""
    backup_dir = Path(settings.BACKUP_DIR)
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = timezone.now().strftime('%Y%m%d_%H%M%S')
    db_conf = settings.DATABASES['default']
    engine = db_conf.get('ENGINE', '')

    if 'mysql' in engine:
        filename = f'doorasho_backup_{timestamp}.sql'
        filepath = backup_dir / filename
        cmd = [
            'mysqldump',
            '-h', str(db_conf.get('HOST', 'mysql')),
            '-P', str(db_conf.get('PORT', '3306')),
            '-u', str(db_conf.get('USER', 'root')),
            '--single-transaction',
            '--routines',
            '--triggers',
            str(db_conf.get('NAME')),
        ]
        env = os.environ.copy()
        if db_conf.get('PASSWORD'):
            env['MYSQL_PWD'] = str(db_conf['PASSWORD'])
        with open(filepath, 'wb') as out_f:
            proc = subprocess.run(cmd, env=env, stdout=out_f, stderr=subprocess.PIPE, check=False)
        if proc.returncode != 0:
            if filepath.exists():
                filepath.unlink()
            err = proc.stderr.decode('utf-8', errors='replace')
            raise RuntimeError(f'mysqldump failed: {err}')
    else:
        filename = f'doorasho_backup_{timestamp}.sqlite3'
        filepath = backup_dir / filename
        src = Path(db_conf['NAME'])
        if src.exists():
            shutil.copy2(src, filepath)
        else:
            filepath.write_text('', encoding='utf-8')

    size = filepath.stat().st_size if filepath.exists() else 0
    backup = BackupLog.objects.create(file=str(filename), size=size)

    # Prune backups older than retention days (default 14 days)
    cutoff = timezone.now() - timedelta(days=getattr(settings, 'BACKUP_RETENTION_DAYS', 14))
    old_logs = BackupLog.objects.filter(created_at__lt=cutoff)
    for old in old_logs:
        old_path = backup_dir / Path(old.file).name
        if old_path.exists():
            old_path.unlink(missing_ok=True)
    old_logs.delete()

    log_audit(actor=actor, action='DATABASE_BACKUP', details={'file': filename, 'size': size})
    return backup


@shared_task
def backup_database_task():
    try:
        backup = run_database_backup()
        return {'status': 'ok', 'file': backup.file, 'size': backup.size}
    except Exception as exc:
        create_notification(
            title='Cilad Backup-ka Database-ka',
            body=f'Backup-ka otomaatiga ah wuu fashilmay: {exc}',
            notif_type='ALERT',
        )
        return {'status': 'error', 'detail': str(exc)}
