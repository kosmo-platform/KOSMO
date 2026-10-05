"""GitHub Device Flow. Codes stay in this single-worker backend until consumed."""

import math
import secrets
import threading
import time
from dataclasses import dataclass, field

import httpx

from app.core.config import settings
from app.core.errors import http_error
from app.modules.api_keys.service import ApiKeysService
from app.modules.github.schemas import GitHubDevicePollResponse, GitHubDeviceStartResponse

DEVICE_URL = "https://github.com/login/device/code"
TOKEN_URL = "https://github.com/login/oauth/access_token"
VERIFICATION_URI = "https://github.com/login/device"
# workflow is needed when generated code contains .github/workflows files.
SCOPES = {"repo", "read:user", "workflow"}


@dataclass
class _Authorization:
    authorization_id: str
    client_id: str
    device_code: str = field(repr=False)
    expires_at: float
    next_poll_at: float
    interval: int
    in_flight: bool = False


class GitHubDeviceFlow:
    def __init__(self, keys: ApiKeysService):
        self.keys = keys
        self._lock = threading.Lock()
        # One pending authorization per user; a restart requires a new code.
        self._pending: dict[str, _Authorization] = {}

    @staticmethod
    def _post(url: str, data: dict) -> dict:
        try:
            response = httpx.post(
                url, data=data, headers={"Accept": "application/json"}, timeout=15
            )
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError
            return result
        except (httpx.HTTPError, ValueError) as exc:
            raise http_error(
                "github_device_network_error: No se pudo contactar con GitHub. Inténtalo de nuevo.",
                status_code=502,
            ) from exc

    @staticmethod
    def _provider_error(error: str):
        if error == "device_flow_disabled":
            message = "Activa Enable Device Flow en la OAuth App de KOSMO."
        elif error == "incorrect_client_credentials":
            message = "Revisa el Client ID de la OAuth App de KOSMO."
        else:
            message = "GitHub no pudo completar la autorización. Inicia una nueva conexión."
        return http_error(
            f"github_device_{error if error in ('device_flow_disabled', 'incorrect_client_credentials') else 'error'}: {message}",
            status_code=400,
        )

    def start(self, user_id: str) -> GitHubDeviceStartResponse:
        client_id = (settings.github_client_id or "").strip()
        if not client_id:
            raise http_error(
                "github_oauth_not_configured: Configura GITHUB_CLIENT_ID para conectar GitHub.",
                status_code=400,
            )
        data = self._post(DEVICE_URL, {"client_id": client_id, "scope": " ".join(sorted(SCOPES))})
        if data.get("error"):
            raise self._provider_error(data["error"])
        try:
            expires_in = int(data["expires_in"])
            interval = max(5, int(data.get("interval", 5)))
            if (
                not isinstance(data["device_code"], str)
                or not data["device_code"]
                or not isinstance(data["user_code"], str)
                or not data["user_code"]
                or expires_in <= 0
                or data["verification_uri"] != VERIFICATION_URI
            ):
                raise ValueError
        except (KeyError, ValueError, TypeError) as exc:
            raise http_error(
                "github_device_invalid_response: Respuesta de GitHub no válida.", status_code=502
            ) from exc
        now = time.monotonic()
        authorization_id = secrets.token_urlsafe(32)
        with self._lock:
            self._pending = {
                uid: item for uid, item in self._pending.items() if item.expires_at > now
            }
            self._pending[user_id] = _Authorization(
                authorization_id,
                client_id,
                data["device_code"],
                now + expires_in,
                now + interval,
                interval,
            )
        return GitHubDeviceStartResponse(
            authorization_id=authorization_id,
            user_code=data["user_code"],
            verification_uri=VERIFICATION_URI,
            expires_in=expires_in,
            interval=interval,
        )

    def _get(self, user_id: str, authorization_id: str) -> _Authorization:
        item = self._pending.get(user_id)
        if not item or not secrets.compare_digest(item.authorization_id, authorization_id):
            raise http_error(
                "github_device_not_found: Inicia una nueva conexión con GitHub.", status_code=404
            )
        return item

    def poll(
        self, access_token: str, user_id: str, authorization_id: str
    ) -> GitHubDevicePollResponse:
        with self._lock:
            item = self._get(user_id, authorization_id)
            now = time.monotonic()
            if now >= item.expires_at:
                del self._pending[user_id]
                return GitHubDevicePollResponse(status="expired")
            if item.in_flight or now < item.next_poll_at:
                return GitHubDevicePollResponse(
                    status="pending",
                    interval=max(item.interval, math.ceil(item.next_poll_at - now)),
                )
            item.in_flight = True
            item.next_poll_at = now + item.interval
        try:
            data = self._post(
                TOKEN_URL,
                {
                    "client_id": item.client_id,
                    "device_code": item.device_code,
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                },
            )
            with self._lock:
                # Cancellation/disconnection/new authorization must win over a late token response.
                if self._pending.get(user_id) is not item:
                    raise http_error(
                        "github_device_not_found: Conexión cancelada. Inicia una nueva autorización.",
                        status_code=404,
                    )
                if time.monotonic() >= item.expires_at:
                    del self._pending[user_id]
                    return GitHubDevicePollResponse(status="expired")
                error = data.get("error")
                if error == "authorization_pending":
                    return GitHubDevicePollResponse(status="pending", interval=item.interval)
                if error == "slow_down":
                    item.interval = max(item.interval + 5, int(data.get("interval", 0)))
                    item.next_poll_at = time.monotonic() + item.interval
                    return GitHubDevicePollResponse(status="pending", interval=item.interval)
                if error in ("access_denied", "expired_token"):
                    del self._pending[user_id]
                    return GitHubDevicePollResponse(
                        status="denied" if error == "access_denied" else "expired"
                    )
                if error:
                    del self._pending[user_id]
                    raise self._provider_error(error)
                token = data.get("access_token")
                scopes = set(str(data.get("scope", "")).replace(",", " ").split())
                if "user" in scopes:
                    scopes.add("read:user")
                if not isinstance(token, str) or not token or not SCOPES.issubset(scopes):
                    del self._pending[user_id]
                    raise http_error(
                        "github_scopes_missing: Autoriza los permisos de repositorios y workflows de KOSMO.",
                        status_code=403,
                    )
                if data.get("expires_in") or data.get("refresh_token"):
                    del self._pending[user_id]
                    raise http_error(
                        "github_device_expiring_tokens: Desactiva Expire user access tokens en la OAuth App de KOSMO.",
                        status_code=400,
                    )
                try:
                    # Existing per-user encrypted storage also serves repo operations and codegen.
                    self.keys.save_key(access_token, user_id, "github", token)
                except Exception as exc:
                    del self._pending[user_id]
                    raise http_error(
                        "github_device_save_failed: No se pudo guardar la conexión de GitHub. Inténtalo de nuevo.",
                        status_code=502,
                    ) from exc
                del self._pending[user_id]
                return GitHubDevicePollResponse(status="authorized")
        finally:
            with self._lock:
                item.in_flight = False

    def cancel(self, user_id: str, authorization_id: str) -> None:
        with self._lock:
            self._get(user_id, authorization_id)
            del self._pending[user_id]

    def disconnect(self, access_token: str, user_id: str) -> None:
        with self._lock:
            self._pending.pop(user_id, None)
            self.keys.delete_key(access_token, user_id, "github")
