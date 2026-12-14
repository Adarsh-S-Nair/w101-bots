"""Tesseract via pipes. No screenshots, recognized text or temporary files on disk."""
import shutil
import subprocess

import cv2


class OcrUnavailable(Exception):
    pass


def recognize(binary, mode):
    exe = shutil.which("tesseract") or r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    try:
        result = subprocess.run([exe, "stdin", "stdout", "--psm", str(mode), "-l", "eng"],
                                input=cv2.imencode(".png", binary)[1].tobytes(),
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
                                timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        raise OcrUnavailable() from None
    return result.stdout.decode("utf-8", errors="replace")
