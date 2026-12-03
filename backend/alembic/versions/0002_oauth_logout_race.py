"""Coordinate browser-scoped OAuth login and logout."""

from alembic import op
import sqlalchemy as sa


revision = "0002_oauth_logout_race"
down_revision = "0001_accounts_and_watchlists"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("auth_sessions", sa.Column("browser_binding_hash", sa.LargeBinary()))
    op.add_column("oauth_login_attempts", sa.Column("consumed_at", sa.DateTime(timezone=True)))
    op.create_index("ix_auth_sessions_browser_binding_hash", "auth_sessions", ["browser_binding_hash"])
    op.create_index("ix_oauth_login_attempts_browser_binding_hash", "oauth_login_attempts", ["browser_binding_hash"])


def downgrade() -> None:
    op.drop_index("ix_oauth_login_attempts_browser_binding_hash", table_name="oauth_login_attempts")
    op.drop_index("ix_auth_sessions_browser_binding_hash", table_name="auth_sessions")
    op.drop_column("oauth_login_attempts", "consumed_at")
    op.drop_column("auth_sessions", "browser_binding_hash")
