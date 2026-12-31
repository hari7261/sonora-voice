"""Store per-agent turn taking and speech settings."""
from alembic import op

revision = "0003_call_preferences"
down_revision = "0002_platform_extensions"


def upgrade() -> None:
    op.execute("""ALTER TABLE vachaspati_private.vachaspati_agents
        ADD COLUMN IF NOT EXISTS call_preferences jsonb NOT NULL DEFAULT '{}'::jsonb""")


def downgrade() -> None:
    op.execute("ALTER TABLE vachaspati_private.vachaspati_agents DROP COLUMN IF EXISTS call_preferences")
