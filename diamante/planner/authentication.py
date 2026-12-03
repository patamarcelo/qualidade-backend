"""Planner-only authentication using the operational Firebase project's ID tokens."""
import logging
import os
from dataclasses import dataclass

from google.auth.transport.requests import Request
from google.oauth2 import id_token
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed, APIException
from rest_framework.permissions import BasePermission

logger = logging.getLogger(__name__)


class PlannerAuthUnavailable(APIException):
    status_code = 503
    default_detail = "Autenticação do Planner indisponível."


@dataclass(frozen=True)
class PlannerIdentity:
    uid: str
    is_admin: bool
    is_authenticated: bool = True


class PlannerFirebaseAuthentication(BaseAuthentication):
    def authenticate_header(self, request):
        return "Bearer"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts:
            return None
        if len(parts) != 2 or parts[0].lower() != b"bearer":
            raise AuthenticationFailed("Use o token individual do Firebase.")
        project_id = os.environ.get("PLANNER_FIREBASE_PROJECT_ID", "").strip()
        if not project_id:
            logger.error("PLANNER_FIREBASE_PROJECT_ID is missing")
            raise PlannerAuthUnavailable()
        try:
            token = parts[1].decode("ascii")
            claims = id_token.verify_firebase_token(token, Request(), audience=project_id)
        except Exception:
            raise AuthenticationFailed("Token Firebase inválido ou expirado.")
        uid = claims.get("sub")
        if (claims.get("iss") != f"https://securetoken.google.com/{project_id}"
                or claims.get("aud") != project_id
                or not isinstance(uid, str) or not uid or len(uid) > 128):
            raise AuthenticationFailed("Token Firebase inválido.")
        return (PlannerIdentity(uid=uid, is_admin=claims.get("admin") is True and claims.get("isActive") is not False), None)


class IsPlannerAdmin(BasePermission):
    message = "O Planner é exclusivo para superadministradores."

    def has_permission(self, request, view):
        return isinstance(request.user, PlannerIdentity) and request.user.is_admin
