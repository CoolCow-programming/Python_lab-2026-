from fastapi import (
    Depends,
    HTTPException,
    Request,
)

from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)

from ..domain.principal import Principal


bearer = HTTPBearer(auto_error=False)


async def get_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = (
        Depends(bearer)
    ),
) -> Principal:
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Требуется Bearer-токен",
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )

    auth = request.app.state.auth

    principal = auth.authenticate(
        credentials.credentials
    )

    if principal is None:
        raise HTTPException(
            status_code=401,
            detail="Недействительный токен",
            headers={
                "WWW-Authenticate": "Bearer",
            },
        )

    return principal