from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.data.db import get_session_factory
from app.data.models import AuthSession, OAuthLoginAttempt, User


def _lock_browsers(session: Session, *binding_hashes: bytes) -> None:
    # Sort the actual lock keys. Every row comparison still uses the full hash.
    keys = {int.from_bytes(binding_hash[:8], "big", signed=True) for binding_hash in binding_hashes}
    for key in sorted(keys):
        session.execute(select(func.pg_advisory_xact_lock(key)))


def save_login_attempt(attempt: OAuthLoginAttempt) -> None:
    factory = get_session_factory()
    # Commit housekeeping before acquiring a browser lock.
    with factory.begin() as session:
        session.execute(delete(OAuthLoginAttempt).where(OAuthLoginAttempt.expires_at <= func.now()))
        session.execute(delete(AuthSession).where(AuthSession.expires_at <= func.now()))
    with factory.begin() as session:
        _lock_browsers(session, attempt.browser_binding_hash)
        session.add(attempt)


def consume_login_attempt(state_hash: bytes, binding_hash: bytes) -> tuple[str, str] | None:
    with get_session_factory().begin() as session:
        attempt = session.execute(
            update(OAuthLoginAttempt)
            .where(
                OAuthLoginAttempt.state_hash == state_hash,
                OAuthLoginAttempt.browser_binding_hash == binding_hash,
                OAuthLoginAttempt.expires_at > func.now(),
                OAuthLoginAttempt.consumed_at.is_(None),
            )
            .values(consumed_at=func.now())
            .returning(OAuthLoginAttempt.nonce, OAuthLoginAttempt.pkce_verifier)
        ).one_or_none()
        return tuple(attempt) if attempt is not None else None


def create_session(
    google_sub: str, email: str | None, display_name: str | None,
    token_hash: bytes, expires_at: datetime, previous_token_hash: bytes | None,
    *, login_attempt: tuple[bytes, bytes] | None = None,
) -> bool:
    binding_hash = None
    with get_session_factory().begin() as session:
        if login_attempt is not None:
            state_hash, binding_hash = login_attempt
            _lock_browsers(session, binding_hash)
            claimed = session.execute(
                delete(OAuthLoginAttempt).where(
                    OAuthLoginAttempt.state_hash == state_hash,
                    OAuthLoginAttempt.browser_binding_hash == binding_hash,
                    OAuthLoginAttempt.consumed_at.is_not(None),
                    OAuthLoginAttempt.expires_at > func.clock_timestamp(),
                ).returning(OAuthLoginAttempt.state_hash)
            ).scalar_one_or_none()
            if claimed is None:
                return False

        profile = insert(User).values(google_sub=google_sub, email=email, display_name=display_name)
        user_id: UUID = session.execute(
            profile.on_conflict_do_update(
                index_elements=[User.google_sub],
                set_={"email": profile.excluded.email, "display_name": profile.excluded.display_name,
                      "updated_at": func.now()},
            ).returning(User.id)
        ).scalar_one()
        previous_sessions = []
        if previous_token_hash is not None:
            previous_sessions.append(AuthSession.token_hash == previous_token_hash)
        if binding_hash is not None:
            previous_sessions.append(AuthSession.browser_binding_hash == binding_hash)
        if previous_sessions:
            session.execute(update(AuthSession).where(
                or_(*previous_sessions), AuthSession.revoked_at.is_(None)
            ).values(revoked_at=func.now()))
        session.add(AuthSession(
            token_hash=token_hash, user_id=user_id, expires_at=expires_at, browser_binding_hash=binding_hash,
        ))
    return True


def find_session_user(token_hash: bytes) -> User | None:
    with get_session_factory()() as session:
        return session.scalar(select(User).join(AuthSession).where(
            AuthSession.token_hash == token_hash,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > func.now(),
        ))


def logout_browser(
    token_hash: bytes | None, binding_hash: bytes | None, *, verified_csrf: bool,
) -> bool:
    with get_session_factory().begin() as session:
        request_bindings = {binding_hash} if binding_hash is not None else set()
        related_bindings = request_bindings.copy()
        if token_hash is not None:
            # Rotation revokes the presented session, but its binding still identifies the browser.
            persisted_binding = session.scalar(select(AuthSession.browser_binding_hash).where(
                AuthSession.token_hash == token_hash,
            ))
            if persisted_binding is not None:
                related_bindings.add(persisted_binding)

        _lock_browsers(session, *related_bindings)
        live_sessions = (AuthSession.revoked_at.is_(None), AuthSession.expires_at > func.clock_timestamp())
        if token_hash is not None and not verified_csrf and related_bindings:
            has_live_session = select(AuthSession.token_hash).where(
                AuthSession.browser_binding_hash.in_(related_bindings), *live_sessions,
            ).exists()
            if session.scalar(select(has_live_session)):
                return False

        # Only verified CSRF authorizes cancellation through the presented session's stored binding.
        bindings_to_cancel = related_bindings if verified_csrf else request_bindings
        if bindings_to_cancel:
            session.execute(delete(OAuthLoginAttempt).where(
                OAuthLoginAttempt.browser_binding_hash.in_(bindings_to_cancel),
            ))
            session.execute(update(AuthSession).where(
                AuthSession.browser_binding_hash.in_(bindings_to_cancel), *live_sessions,
            ).values(revoked_at=func.now()))
        if token_hash is not None and verified_csrf:
            session.execute(update(AuthSession).where(
                AuthSession.token_hash == token_hash, AuthSession.revoked_at.is_(None)
            ).values(revoked_at=func.now()))
    return True
