#!/usr/bin/env python
"""Django entry point.
What it does: sets DJANGO_SETTINGS_MODULE and hands off to Django.
Run it from backend/:  python manage.py runserver / migrate / check
"""
import os
import sys


def main():
    """Set up Django and run the requested management command."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Is it installed in the active venv? "
            "Run: ../.venv/bin/pip install -r requirements.txt"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
