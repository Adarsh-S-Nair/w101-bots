"""Wizard Companion. Explicit routes only, served through an HTTPS proxy on loopback."""
from base64 import urlsafe_b64encode
from hashlib import sha256
from http.cookies import SimpleCookie
import json
import re
import secrets
import threading
import time

from src.launcher import ROOT

COOKIE = "__Host-wizard"
TTL = 30 * 86400
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/phone.js": ("phone.js", "text/javascript"),
    "/phone.css": ("phone.css", "text/css"),
    "/icon.png": ("icon.png", "image/png"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/worker.js": ("worker.js", "text/javascript"),
}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
          "font-src data:; img-src 'self' blob: data:; connect-src 'self'; "
          "worker-src 'self'; manifest-src 'self'; frame-ancestors 'none'; "
          "form-action 'none'; base-uri 'none'")


class Unavailable(Exception):
    """A display-safe reason for declining a request."""


def _protect(raw, decrypt=False):
    import win32crypt
    if decrypt:
        return win32crypt.CryptUnprotectData(raw, None, None, None, 1)[1]
    return win32crypt.CryptProtectData(raw, "Wizard Companion", None, None, None, 1)


def _vapid(data):
    from py_vapid import Vapid
    return Vapid.from_pem(data["key"].encode("ascii"))


def _public(data):
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    key = _vapid(data).public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return urlsafe_b64encode(key).decode().rstrip("=")


def valid_push(sub):
    # Only mainstream browser push services, no custom destinations or redirects.
    if not isinstance(sub, dict) or not isinstance(sub.get("keys"), dict):
        return False
    endpoint = sub.get("endpoint")
    return (isinstance(endpoint, str) and bool(re.fullmatch(
        r"https://(?:fcm\.googleapis\.com|(?:[a-z0-9-]+\.)?push\.apple\.com|"
        r"updates\.push\.services\.mozilla\.com)/[A-Za-z0-9_:./%=?&-]{10,2048}", endpoint))
        and all(isinstance(sub["keys"].get(k), str) and re.fullmatch(r"[A-Za-z0-9_-]{16,130}={0,2}",
                sub["keys"][k]) for k in ("auth", "p256dh")))


def send_push(sub, key, origin, message):
    from pywebpush import webpush
    from requests import Session

    class Direct(Session):
        def post(self, *args, **kwargs):
            return super().post(*args, **dict(kwargs, allow_redirects=False))

    with Direct() as session:
        session.trust_env = False
        response = webpush(sub, data=message, vapid_private_key=key, requests_session=session,
                           vapid_claims={"sub": origin}, ttl=600, timeout=8)
        if not 200 <= response.status_code < 300:
            raise ValueError("Push rejected")


class Pairing:
    """One paired browser per PC. The browser secret is never stored on disk in plaintext."""
    def __init__(self, path, origin):
        self.path, self.origin = path, origin
        self.lock = threading.RLock()
        self.code, self.expires, self.tries = "", 0, 0
        self.data = {}
        self.push_error = False
        self.sending = threading.Lock()
        if path.exists():
            data = json.loads(_protect(path.read_bytes(), decrypt=True))
            if data.get("origin") == origin and data.get("until", 0) > time.time():
                self.data = data

    def _store(self, data):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(_protect(json.dumps(data).encode()))
        tmp.replace(self.path)
        self.data = data

    def issue(self):
        with self.lock:
            self.code = f"{secrets.randbelow(10**10):010d}"
            self.expires, self.tries = time.monotonic() + 300, 5
            return self.code

    def revoke(self):
        with self.lock:
            self.code, self.data = "", {}
            self.path.unlink(missing_ok=True)

    def pair(self, code):
        with self.lock:
            if not self.code or not self.tries or time.monotonic() >= self.expires:
                return None
            self.tries -= 1
            if not isinstance(code, str) or not code.isascii() or not secrets.compare_digest(code, self.code):
                return None
            from py_vapid import Vapid
            key = Vapid()
            key.generate_keys()
            token = secrets.token_urlsafe(32)
            self._store(dict(origin=self.origin, token=sha256(token.encode()).hexdigest(),
                             until=time.time()+TTL, key=key.private_pem().decode()))
            self.code = ""
            return token

    def valid(self, token):
        with self.lock:
            return time.time() < self.data.get("until", 0) and secrets.compare_digest(
                self.data["token"], sha256(token.encode()).hexdigest())

    def alerts(self, token, sub):
        with self.lock:
            if not self.valid(token) or sub is not None and not valid_push(sub):
                raise Unavailable("This phone’s notification service is unavailable.")
            self._store(dict(self.data, push=sub))
            self.push_error = False

    def notify(self, text):
        data = self.data
        if not data.get("push") or time.time() >= data["until"]:
            return

        def deliver():
            with self.sending:
                if data is not self.data:
                    return
                try:
                    send_push(data["push"], _vapid(data), self.origin, text)
                    self.push_error = False
                except Exception:
                    self.push_error = True
        threading.Thread(target=deliver, daemon=True).start()


class PhoneAPI:
    def __init__(self, pairing, dispatch):
        self.pairing, self.dispatch = pairing, dispatch
        self.assets = {url: ((ROOT / "desktop/dist/phone" / name).read_bytes(), mime)
                       for url, (name, mime) in ASSETS.items()}
        self.preview_lock = threading.Lock()
        self.next_frame = 0
        self.active = True

    def __call__(self, env, respond):
        headers = [("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                   ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", POLICY),
                   ("X-Frame-Options", "DENY"), ("Cross-Origin-Resource-Policy", "same-origin")]

        def reply(status, result, mime="application/json"):
            body = result if isinstance(result, bytes) else json.dumps(result, allow_nan=False).encode()
            respond(status, headers + [("Content-Type", mime), ("Content-Length", str(len(body)))])
            return [body]

        p = self.pairing
        path = env["PATH_INFO"]
        method = env["REQUEST_METHOD"]
        if (not self.active or env.get("REMOTE_ADDR") != "127.0.0.1"
                or "https://" + env.get("HTTP_HOST", "").lower() != p.origin):
            return reply("403 Forbidden", {})
        if method == "GET" and path in self.assets:
            return reply("200 OK", *self.assets[path])
        if (method != "POST" or env.get("HTTP_ORIGIN") != p.origin
                or env.get("HTTP_X_WIZARD") != "1" or env.get("CONTENT_TYPE") != "application/json"):
            return reply("403 Forbidden", {})
        try:
            size = int(env.get("CONTENT_LENGTH") or 0)
            if not 1 <= size <= 8192:
                raise ValueError
            body = json.loads(env["wsgi.input"].read(size))
            if not isinstance(body, dict):
                raise ValueError
        except (ValueError, RecursionError):
            return reply("400 Bad Request", {})
        try:
            if path == "/pair":
                token = p.pair(body.get("code"))
                if not token:
                    return reply("401 Unauthorized", {"error": "Check the code or request a new one on the PC."})
                headers.append(("Set-Cookie", f"{COOKIE}={token}; Max-Age={TTL}; Path=/; Secure; HttpOnly; SameSite=Strict"))
                return reply("200 OK", {})
            jar = SimpleCookie()
            jar.load(env.get("HTTP_COOKIE", ""))
            token = jar[COOKIE].value if COOKIE in jar else ""
            if not p.valid(token):
                return reply("401 Unauthorized", {})
            if path == "/state":
                state = self.dispatch("state", {}, token)
                state.update(alerts=bool(p.data.get("push")), pushError=p.push_error,
                             publicKey=_public(p.data))
                return reply("200 OK", state)
            if path == "/action":
                return reply("200 OK", self.dispatch("action", body, token))
            if path == "/alerts" and "subscription" in body:
                p.alerts(token, body["subscription"])
                return reply("200 OK", {})
            if path == "/image":
                if not self.preview_lock.acquire(blocking=False):
                    raise Unavailable("Preview busy.")
                try:
                    if body.get("id"):
                        image = self.dispatch("image", body, token)
                        return reply("200 OK", image, "image/png")
                    if time.monotonic() < self.next_frame:
                        raise Unavailable("Waiting for the next frame.")
                    self.next_frame = time.monotonic() + 1.5
                    image = game_image()
                    if not self.active or not p.valid(token):
                        return reply("401 Unauthorized", {})
                    return reply("200 OK", image, "image/jpeg")
                finally:
                    self.preview_lock.release()
            return reply("404 Not Found", {})
        except Unavailable as exc:
            return reply("409 Conflict", {"error": str(exc)})
        except Exception:
            return reply("503 Service Unavailable", {"error": "Check the launcher on your PC."})


def game_image():
    """Encode only the foreground game client's pixels. No desktop or login fallback."""
    from src.garden_auto import desktop_blocker
    from src.utils.game_capture import observe_window
    import cv2
    try:
        if desktop_blocker() not in ("", "active"):
            raise Unavailable()
        _, frame = observe_window()
        if frame:
            pixels = frame.capture((0, 0, frame.width, frame.height))
            if pixels is not None:
                scale = min(1, 1152/frame.width, 720/frame.height)
                reduced = cv2.resize(pixels, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                from src.launcher_vision import decorate_preview
                decorate_preview(reduced, frame)
                ok, jpeg = cv2.imencode(".jpg", reduced, [cv2.IMWRITE_JPEG_QUALITY, 75])
                if ok and frame.current() and desktop_blocker() in ("", "active"):
                    return jpeg.tobytes()
    except Exception:
        pass
    raise Unavailable("Bring Wizard101 to the front on your PC to see the game.")
