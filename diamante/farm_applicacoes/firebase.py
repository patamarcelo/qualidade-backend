"""Isolated Firebase Admin app for FarmApplicacoes; never use the default app."""
import base64
import json
import os
from threading import Lock

import firebase_admin
from firebase_admin import credentials

APP_NAME = "farm_applicacoes"
PROJECT_ID = "balanca-ubs"
ENV_NAME = "FARM_APPLICACOES_FIREBASE_SERVICE_ACCOUNT_B64"
_lock = Lock()


def get_farm_firebase_app():
    with _lock:
        try:
            app = firebase_admin.get_app(APP_NAME)
        except ValueError:
            encoded = os.environ.get(ENV_NAME)
            if not encoded:
                raise RuntimeError(f"{ENV_NAME} não configurada.")
            info = json.loads(base64.b64decode(encoded, validate=True))
            if info.get("project_id") != PROJECT_ID:
                raise RuntimeError("Credencial Firebase não pertence ao projeto balanca-ubs.")
            app = firebase_admin.initialize_app(
                credentials.Certificate(info),
                options={"projectId": PROJECT_ID},
                name=APP_NAME,
            )
        if app.project_id != PROJECT_ID:
            raise RuntimeError("Projeto Firebase FarmApplicacoes inválido.")
        return app
