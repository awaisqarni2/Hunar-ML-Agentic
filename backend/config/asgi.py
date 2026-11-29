"""ASGI entry point (async servers use this).
What it does: loads Django settings and returns the ASGI app.
"""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_asgi_application()
