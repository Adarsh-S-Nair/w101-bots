"""Remember one bot-launched Wizard101 process across worker and launcher restarts."""
import json
import logging
import math
import os
from pathlib import Path

import psutil

from src.utils.game_session import GameSession, detect_game


def _path():
    return Path(os.getenv("LOCALAPPDATA", Path.home())) / "W101 Bot Launcher" / "bot-client.json"


def remember_client(session, patcher_pid):
    """Only the client spawned by the patcher we clicked can be reclaimed."""
    if session.kind != "client" or not patcher_pid or detect_game() != session:
        return False
    try:
        process = psutil.Process(session.pid)
        if process.ppid() != patcher_pid:
            return False
        data = dict(pid=session.pid, created=process.create_time())
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="ascii")
        tmp.replace(path)
        return True
    except (OSError, psutil.Error):
        return False


def _read():
    try:
        data = json.loads(_path().read_text(encoding="ascii"))
        pid, created = data["pid"], data["created"]
        if (type(pid) is int and 0 < pid < 2**32 and type(created) in (float, int)
                and 0 < created and math.isfinite(created)):
            return GameSession("client", pid), created
    except FileNotFoundError:
        return None, None
    except (OSError, TypeError, ValueError, KeyError, OverflowError) as exc:
        raise RuntimeError("Couldn’t read the saved Wizard101 session.") from exc
    raise RuntimeError("Invalid saved Wizard101 session.")


def forget_client(session):
    try:
        if _read()[0] == session and not psutil.pid_exists(session.pid):
            _path().unlink(missing_ok=True)
    except (OSError, RuntimeError, psutil.Error):
        logging.getLogger("w101_bot").warning("Couldn’t clear the closed Wizard101 session.")


def remembered_client():
    session, created = _read()
    if not session:
        return None
    try:
        if psutil.Process(session.pid).create_time() != created:
            return None  # Windows reused the PID.
    except psutil.NoSuchProcess:
        forget_client(session)
        return None
    except (OSError, psutil.Error) as exc:
        raise RuntimeError("Couldn’t verify the saved Wizard101 process.") from exc
    if detect_game() != session:
        raise RuntimeError("Couldn’t identify a single matching Wizard101 client.")
    return session
