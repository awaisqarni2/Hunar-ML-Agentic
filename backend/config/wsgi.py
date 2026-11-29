"""WSGI entry point (production servers use this).
What it does: loads Django settings and returns the WSGI app.
"""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_wsgi_application()
