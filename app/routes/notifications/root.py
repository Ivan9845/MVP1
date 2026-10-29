# Открывает персональный SSE-поток только для авторизованного пользователя.
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.auth.current_user import CurrentUser, oauth2
from app.auth.security import authenticated_token_expiry
from app.notifications.sse import event_stream

router = APIRouter(prefix="/notifications", tags=["notifications"])


# Открывает SSE-поток текущего пользователя с ограничением по сроку JWT.
@router.get(
    "/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def stream(request: Request, context: CurrentUser, token: Annotated[str, Depends(oauth2)]):
    settings = request.app.state.settings
    expires_at = authenticated_token_expiry(token, settings.jwt_secret.get_secret_value())
    return StreamingResponse(
        event_stream(
            request,
            request.app.state.notification_hub,
            context.user_id,
            keepalive=settings.sse_keepalive_seconds,
            expires_at=expires_at,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
