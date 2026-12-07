from fastapi import APIRouter, Depends, Request

from app.core.limiter import rate_limit
from app.modules.api_keys.schemas import (
    ApiKeysResponse,
    DeleteKeyResponse,
    RevealRequest,
    RevealResponse,
    SaveKeyRequest,
    TestKeyRequest,
    TestKeyResponse,
)
from app.modules.api_keys.service import ApiKeysService
from app.modules.auth.dependencies import CurrentUser, get_current_user

router = APIRouter(prefix="/auth/me/api-keys", tags=["api-keys"])


@router.get("", response_model=ApiKeysResponse)
@rate_limit("60/minute")
def get_keys(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> ApiKeysResponse:
    api_keys_service = ApiKeysService()
    decrypted_keys = api_keys_service.get_keys(current_user.access_token, current_user.id)
    from app.core.crypto import mask_key

    return ApiKeysResponse(
        keys={
            provider_name: mask_key(secret_value)
            for provider_name, secret_value in decrypted_keys.items()
        }
    )


@router.put("", response_model=ApiKeysResponse)
@rate_limit("15/minute")
def save_key(
    request_body: SaveKeyRequest,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> ApiKeysResponse:
    api_keys_service = ApiKeysService()
    masked_keys = api_keys_service.save_key(
        current_user.access_token,
        current_user.id,
        request_body.provider,
        request_body.key,
    )
    return ApiKeysResponse(keys=masked_keys)


@router.delete("/{provider}", response_model=DeleteKeyResponse)
@rate_limit("15/minute")
def delete_key(
    provider: str,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> DeleteKeyResponse:
    api_keys_service = ApiKeysService()
    masked_keys = api_keys_service.delete_key(current_user.access_token, current_user.id, provider)
    return DeleteKeyResponse(keys=masked_keys, provider=provider)


@router.post("/test", response_model=TestKeyResponse)
@rate_limit("10/minute")
def test_unsaved_key(
    request_body: TestKeyRequest,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> TestKeyResponse:
    api_keys_service = ApiKeysService()
    is_valid, validation_error = api_keys_service.test_key(
        request_body.provider, request_body.key
    )
    return TestKeyResponse(
        ok=is_valid, provider=request_body.provider, error=validation_error
    )


@router.post("/{provider}/test", response_model=TestKeyResponse)
@rate_limit("10/minute")
def test_saved_key(
    provider: str,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> TestKeyResponse:
    api_keys_service = ApiKeysService()
    is_valid, validation_error = api_keys_service.test_saved_key(
        current_user.access_token, current_user.id, provider
    )
    return TestKeyResponse(ok=is_valid, provider=provider, error=validation_error)


@router.post("/{provider}/reveal", response_model=RevealResponse)
@rate_limit("10/minute")
def reveal_key(
    provider: str,
    request_body: RevealRequest,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> RevealResponse:
    """Reveals the requested API key strictly for the authenticated owner."""
    if not request_body.confirm:
        from app.core.errors import http_error

        raise http_error("Debes confirmar la acción (confirm: true)", status_code=400)
    api_keys_service = ApiKeysService()
    revealed_api_key = api_keys_service.reveal_key(current_user.access_token, current_user.id, provider)
    return RevealResponse(provider=provider, key=revealed_api_key)


@router.post("/{provider}/sync-models", response_model=TestKeyResponse)
@rate_limit("10/minute")
def sync_models_for_provider(
    provider: str,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
) -> TestKeyResponse:
    """Tests the saved API key and refreshes active models from the provider."""
    api_keys_service = ApiKeysService()
    is_valid, validation_error = api_keys_service.test_saved_key(
        current_user.access_token, current_user.id, provider
    )
    return TestKeyResponse(ok=is_valid, provider=provider, error=validation_error)
