from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from voting.services import compute_results_payload


def broadcast_results_update():
    """Safely push updated election results to all connected admin WebSockets."""
    try:
        channel_layer = get_channel_layer()
        if not channel_layer:
            return
        payload = compute_results_payload(include_notifications=True)
        async_to_sync(channel_layer.group_send)(
            'results_live',
            {
                'type': 'results_message',
                'data': payload,
            },
        )
    except Exception:
        # Never block a vote or admin action if Redis/WebSocket layer is unavailable;
        # the frontend automatically falls back to 2-second HTTP polling.
        pass
