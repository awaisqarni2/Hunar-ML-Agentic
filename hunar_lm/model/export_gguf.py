"""Export Hunar-LM to GGUF for llama.cpp.

The conversion itself is done by llama.cpp's converter on the training
machine. This helper records the exact command and refuses to pretend
an export happened when llama.cpp is missing.
"""
import shutil


def gguf_command(model_dir, out_file, quantization="Q8_0"):
    return ["python", "convert_hf_to_gguf.py", model_dir, "--outfile", out_file,
            "--outtype", quantization.lower()]


def export_ready():
    return shutil.which("llama-server") is not None or shutil.which("llama-cli") is not None
