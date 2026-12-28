"""Firebase Admin isolation for KML Unifier (shared Django process)."""
import base64
import json
import os
from threading import Lock

import firebase_admin
from firebase_admin import credentials

APP_NAME = "kmltools"
_lock = Lock()


def init_firebase_admin():
    """Return the KML-specific app; never infer readiness from other apps."""
    with _lock:
        try:
            return firebase_admin.get_app(APP_NAME)
        except ValueError:
            b64 = os.getenv("FIREBASE_SERVICE_ACCOUNT_B64")
            if not b64:
                raise RuntimeError("Env FIREBASE_SERVICE_ACCOUNT_B64 não configurada.")

            data = json.loads(base64.b64decode(b64).decode("utf-8"))
            return firebase_admin.initialize_app(credentials.Certificate(data), name=APP_NAME)
