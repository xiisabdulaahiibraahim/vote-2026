try:
    from celery import shared_task
except ImportError:
    def shared_task(fn):
        return fn
from .models import ElectionSetting
from .services import sync_election_time_state


@shared_task
def auto_close_election_task():
    setting = ElectionSetting.get_solo()
    closed = sync_election_time_state(setting)
    if closed:
        from dashboard.broadcast import broadcast_results_update
        broadcast_results_update()
    return {'auto_closed': closed, 'state': setting.state}
