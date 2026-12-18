"""The address people should be sent to: share cards, emails and link previews."""

import os

DEFAULT_PUBLIC_BASE_URL = "https://runrush.onrender.com"


def public_base_url():
    return (os.environ.get("PUBLIC_BASE_URL") or DEFAULT_PUBLIC_BASE_URL).strip().rstrip("/")


def public_host():
    return public_base_url().split("://", 1)[-1]
