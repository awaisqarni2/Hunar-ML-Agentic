"""Start llama-server for Hunar-LM when the binary/model exist."""
import os
import shutil
import subprocess

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Start the local llama.cpp server for Hunar-LM"

    def handle(self, *args, **options):
        binary = shutil.which("llama-server")
        model = os.environ.get("HUNAR_LM_MODEL", "")
        if not binary:
            raise CommandError("llama-server binary not found; install llama.cpp on the demo machine")
        if not model or not os.path.exists(model):
            raise CommandError("Set HUNAR_LM_MODEL to the exported GGUF file")
        subprocess.run([binary, "-m", model, "--host", "127.0.0.1", "--port", "8080",
                        "-t", "3", "--ctx-size", "2048"], check=False)
