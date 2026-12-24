"""API key endpoints (#151): create (the key shown once), list and revoke.

They need a user's session (`get_current_user`): an API key can't manage keys.
"""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from asistrader.auth.dependencies import get_current_user
from asistrader.db.database import get_db
from asistrader.models.db import User
from asistrader.models.schemas import (
    ApiKeyCreatedResponse,
    ApiKeyCreateRequest,
    ApiKeyListResponse,
    ApiKeySchema,
)
from asistrader.services.api_key_service import (
    ApiKeyNameTakenError,
    ApiKeyNotFoundError,
    create_api_key,
    list_api_keys,
    revoke_api_key,
)

router = APIRouter(prefix="/api/api-keys", tags=["api-keys"])


@router.get("", response_model=ApiKeyListResponse)
def get_api_keys(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiKeyListResponse:
    """The current user's live API keys: name, scope, created and last used."""
    keys = list_api_keys(db, current_user.id)
    return ApiKeyListResponse(api_keys=[ApiKeySchema.model_validate(k) for k in keys])


@router.post("", response_model=ApiKeyCreatedResponse, status_code=status.HTTP_201_CREATED)
def post_api_key(
    request: ApiKeyCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiKeyCreatedResponse:
    """Create a named `simulation` key. The response carries the key itself,
    the only time it is shown."""
    try:
        api_key, key = create_api_key(db, current_user.id, request.name)
    except ApiKeyNameTakenError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    return ApiKeyCreatedResponse(api_key=ApiKeySchema.model_validate(api_key), key=key)


@router.delete("/{api_key_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_api_key(
    api_key_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """Revoke one of the current user's keys: it is refused from then on."""
    try:
        revoke_api_key(db, current_user.id, api_key_id)
    except ApiKeyNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
