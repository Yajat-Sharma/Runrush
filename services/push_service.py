"""Web Push delivery helpers for authenticated RunRush subscriptions."""

import json
import os
from urllib.parse import urlsplit


class PushConfigurationError(RuntimeError):
    """Raised when VAPID delivery is not configured."""


# The addresses browsers hand out for notifications. Anything else would let an
# account point the server at a machine of its choosing.
_PUSH_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "jmt17.google.com")
_PUSH_DOMAINS = (".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")


def is_push_service(endpoint):
    """True when this address belongs to a browser's push service."""
    try:
        parts = urlsplit(endpoint)
        host, port = (parts.hostname or "").lower(), parts.port
    except (TypeError, ValueError, AttributeError):
        return False
    return (
        parts.scheme == "https"
        and port in (None, 443)
        and "@" not in parts.netloc
        and (host in _PUSH_HOSTS or host.endswith(_PUSH_DOMAINS))
    )


def send_push(subscription, payload):
    """Send one JSON payload through the configured Web Push service."""
    if not is_push_service(subscription.get("endpoint")):
        raise ValueError("Not a browser push address.")
    private_key = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
    subject = os.environ.get("VAPID_SUBJECT", "").strip()
    if not private_key or not subject:
        raise PushConfigurationError("VAPID push delivery is not configured.")

    try:
        from pywebpush import webpush
    except ImportError as exc:
        raise PushConfigurationError("The pywebpush dependency is not installed.") from exc

    return webpush(
        subscription_info=subscription,
        data=json.dumps(payload),
        vapid_private_key=private_key,
        vapid_claims={"sub": subject},
    )
