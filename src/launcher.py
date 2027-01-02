"""Desktop launch settings and process management. No desktop bot imports here."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / "data" / "launcher.json"
# Both farming modes now resume a running client and can recover a closed game.
MODES = {"Full workflow": [], "Already in game": [],
         "Game startup only": ["--core-only"]}
OPTIONS = {"farming": tuple(MODES),
           "theme": ("Dark", "Light", "System")}


def default_settings():
    return {key: choices[0] for key, choices in OPTIONS.items()}


def load_settings(path=SETTINGS):
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    settings = default_settings()
    if isinstance(saved, dict):
        for key, choices in OPTIONS.items():
            if saved.get(key) in choices:
                settings[key] = saved[key]
    return settings


def save_settings(settings, path=SETTINGS):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({k: settings[k] for k in OPTIONS}, indent=2), encoding="utf-8")
    temp.replace(path)


def bot_command(bot, mode=None):
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    args = [str(python), "-u", "main.py", "--desktop", "--type", bot]
    if bot == "trivia":
        args.append("--custom-only")
        if mode == "practice":
            raise ValueError("Practice has been removed. Start a reward run explicitly.")
    elif bot == "farming":
        args.extend(MODES[mode])
    return args


def start_process(command, output, *, trivia_started=None):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if "questing" in command:
        env["W101_QUEST_VISION"] = "1"
    if trivia_started is not None:
        env["W101_TRIVIA_STARTED"] = str(trivia_started)
    # The project's OCR utilities use this Windows installation even when
    # Explorer's environment does not include Tesseract on PATH.
    tesseract = Path(r"C:\Program Files\Tesseract-OCR")
    if (tesseract / "tesseract.exe").is_file():
        env["PATH"] = os.pathsep.join([os.environ["PATH"], str(tesseract)])
    process = subprocess.Popen(
        command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    # A foreground launcher can pass activation rights to the new game
    # worker. The worker still checks the client PID before sending input.
    if sys.platform == "win32" and "--type" in command and "trivia" not in command:
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(process.pid)

    def read_output():
        with process.stdout:
            for line in process.stdout:
                output.put(line.rstrip())
        output.put(None)

    threading.Thread(target=read_output, daemon=True).start()
    return process
