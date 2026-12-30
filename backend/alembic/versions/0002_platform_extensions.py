"""Strictly additive schema extensions for real-time voice, reservations, RAG, tools, and ops.

Revision ID: 0002_platform_extensions
Revises: 0001_baseline
Create Date: 2026-12-29
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_platform_extensions"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. SEC-01 fix: distinguish public customer-visible incidents from internal refund reviews.
    op.execute(
        """
        ALTER TABLE vachaspati_private.vachaspati_service_incidents
          ADD COLUMN IF NOT EXISTS public_visible boolean NOT NULL DEFAULT true
        """
    )
    op.execute(
        """
        UPDATE vachaspati_private.vachaspati_service_incidents
          SET public_visible = false
          WHERE title = 'Razorpay refund review'
        """
    )

    # 2. Durable credit reservation lifecycle & reconciliation table.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS vachaspati_private.vachaspati_credit_reservations (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          request_id text NOT NULL UNIQUE,
          account_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_accounts(id) ON DELETE CASCADE,
          capability text NOT NULL CHECK (capability IN ('agent','stt','tts','voice_session')),
          estimated_units bigint NOT NULL CHECK (estimated_units > 0),
          actual_units bigint CHECK (actual_units IS NULL OR actual_units >= 0),
          reserved_credits bigint NOT NULL CHECK (reserved_credits >= 0),
          wallet_reserved bigint NOT NULL DEFAULT 0 CHECK (wallet_reserved >= 0),
          settled_credits bigint CHECK (settled_credits IS NULL OR settled_credits >= 0),
          status text NOT NULL DEFAULT 'reserved'
            CHECK (status IN ('reserved','settled','released','refunded','expired')),
          failure_reason text,
          expires_at timestamptz NOT NULL DEFAULT now() + interval '5 minutes',
          created_at timestamptz NOT NULL DEFAULT now(),
          reconciled_at timestamptz
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS vachaspati_reservations_open_expiry
          ON vachaspati_private.vachaspati_credit_reservations(status, expires_at)
          WHERE status = 'reserved'
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS vachaspati_reservations_account
          ON vachaspati_private.vachaspati_credit_reservations(account_id, created_at DESC)
        """
    )

    # 3. Real-time voice sessions (LiveKit + Pipecat).
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS vachaspati_private.vachaspati_voice_sessions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          account_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_accounts(id) ON DELETE CASCADE,
          agent_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_agents(id) ON DELETE CASCADE,
          conversation_id uuid REFERENCES vachaspati_private.vachaspati_conversations(id) ON DELETE SET NULL,
          room_name text NOT NULL UNIQUE,
          participant_identity text NOT NULL,
          status text NOT NULL DEFAULT 'created'
            CHECK (status IN ('created','active','ended','failed','timeout','expired')),
          transport text NOT NULL DEFAULT 'livekit' CHECK (transport IN ('livekit','websocket','http')),
          worker_id text,
          asr_provider text,
          llm_model text,
          tts_provider text,
          reservation_request_id text,
          origin text,
          end_reason text,
          duration_seconds integer NOT NULL DEFAULT 0 CHECK (duration_seconds >= 0),
          interruption_count integer NOT NULL DEFAULT 0 CHECK (interruption_count >= 0),
          first_response_ms integer,
          asr_latency_ms integer,
          llm_ttft_ms integer,
          tts_ttfb_ms integer,
          credits_charged bigint NOT NULL DEFAULT 0 CHECK (credits_charged >= 0),
          started_at timestamptz NOT NULL DEFAULT now(),
          connected_at timestamptz,
          ended_at timestamptz,
          expires_at timestamptz NOT NULL DEFAULT now() + interval '15 minutes'
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS vachaspati_voice_sessions_account
          ON vachaspati_private.vachaspati_voice_sessions(account_id, started_at DESC)
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS vachaspati_voice_sessions_active
          ON vachaspati_private.vachaspati_voice_sessions(status, expires_at)
          WHERE status IN ('created','active')
        """
    )

    # 4. Knowledge base (RAG) — tenant-scoped sources, chunks, and agent bindings.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS vachaspati_private.vachaspati_knowledge_sources (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          account_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_accounts(id) ON DELETE CASCADE,
          name text NOT NULL CHECK (length(name) BETWEEN 1 AND 160),
          source_type text NOT NULL CHECK (source_type IN ('text','markdown','url','file')),
          status text NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending','processing','ready','failed')),
          content_hash text,
          chunk_count integer NOT NULL DEFAULT 0 CHECK (chunk_count >= 0),
          error_message text,
          created_by uuid REFERENCES vachaspati_private.vachaspati_users(id) ON DELETE SET NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS vachaspati_knowledge_sources_account
          ON vachaspati_private.vachaspati_knowledge_sources(account_id, created_at DESC)
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS vachaspati_private.vachaspati_knowledge_chunks (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          source_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_knowledge_sources(id) ON DELETE CASCADE,
          account_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_accounts(id) ON DELETE CASCADE,
          chunk_index integer NOT NULL CHECK (chunk_index >= 0),
          content text NOT NULL,
          token_estimate integer NOT NULL DEFAULT 0 CHECK (token_estimate >= 0),
          embedding_json jsonb,
          search_vector tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (source_id, chunk_index)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS vachaspati_knowledge_chunks_fts
          ON vachaspati_private.vachaspati_knowledge_chunks USING gin(search_vector)
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS vachaspati_knowledge_chunks_account
          ON vachaspati_private.vachaspati_knowledge_chunks(account_id, source_id)
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS vachaspati_private.vachaspati_agent_knowledge (
          agent_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_agents(id) ON DELETE CASCADE,
          source_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_knowledge_sources(id) ON DELETE CASCADE,
          PRIMARY KEY (agent_id, source_id)
        )
        """
    )

    # 5. Controlled agent tools & execution audit log.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS vachaspati_private.vachaspati_agent_tools (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          account_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_accounts(id) ON DELETE CASCADE,
          agent_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_agents(id) ON DELETE CASCADE,
          name text NOT NULL CHECK (name ~ '^[a-zA-Z0-9_-]{2,64}$'),
          description text NOT NULL DEFAULT '',
          endpoint_url text NOT NULL,
          http_method text NOT NULL DEFAULT 'POST' CHECK (http_method IN ('GET','POST')),
          input_schema jsonb NOT NULL DEFAULT '{}'::jsonb,
          permission_scope text NOT NULL DEFAULT 'external_read',
          requires_confirmation boolean NOT NULL DEFAULT false,
          timeout_ms integer NOT NULL DEFAULT 5000 CHECK (timeout_ms BETWEEN 500 AND 15000),
          enabled boolean NOT NULL DEFAULT true,
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (agent_id, name)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS vachaspati_private.vachaspati_tool_executions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tool_id uuid REFERENCES vachaspati_private.vachaspati_agent_tools(id) ON DELETE SET NULL,
          account_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_accounts(id) ON DELETE CASCADE,
          agent_id uuid NOT NULL REFERENCES vachaspati_private.vachaspati_agents(id) ON DELETE CASCADE,
          conversation_id uuid REFERENCES vachaspati_private.vachaspati_conversations(id) ON DELETE SET NULL,
          status text NOT NULL CHECK (status IN ('pending_confirmation','succeeded','failed','blocked_ssrf','timeout')),
          http_status integer,
          latency_ms integer,
          error_message text,
          created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    # 6. Durable background task tracking (Celery jobs).
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS vachaspati_private.vachaspati_background_tasks (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          task_id text UNIQUE,
          task_name text NOT NULL,
          account_id uuid REFERENCES vachaspati_private.vachaspati_accounts(id) ON DELETE SET NULL,
          status text NOT NULL DEFAULT 'queued'
            CHECK (status IN ('queued','running','succeeded','failed','retrying')),
          attempts integer NOT NULL DEFAULT 0,
          details jsonb NOT NULL DEFAULT '{}'::jsonb,
          error_message text,
          created_at timestamptz NOT NULL DEFAULT now(),
          updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    # 7. Configurable internal provider cost model table.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS vachaspati_private.vachaspati_provider_costs (
          id text PRIMARY KEY,
          category text NOT NULL CHECK (category IN ('llm','stt','tts','media','infra')),
          unit_label text NOT NULL,
          cost_usd_per_unit numeric(14,8) NOT NULL CHECK (cost_usd_per_unit >= 0),
          notes text NOT NULL DEFAULT '',
          updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.get_bind().exec_driver_sql(
        """
        INSERT INTO vachaspati_private.vachaspati_provider_costs(id, category, unit_label, cost_usd_per_unit, notes)
        VALUES
          ('openrouter_free_tier', 'llm', '1k_tokens', 0.00000000, 'Zero token fee on verified :free models; still incurs infra/rate-limit risk'),
          ('openrouter_paid_default', 'llm', '1k_tokens', 0.00100000, 'Configurable blended estimate for paid models'),
          ('sherpa_cpu_stt', 'stt', 'minute', 0.00250000, 'Self-hosted CPU inference amortized estimate'),
          ('faster_whisper_gpu_stt', 'stt', 'minute', 0.00300000, 'Self-hosted GPU inference amortized estimate'),
          ('sherpa_cpu_tts', 'tts', '1k_chars', 0.00200000, 'Self-hosted CPU TTS amortized estimate'),
          ('kokoro_onnx_tts', 'tts', '1k_chars', 0.00150000, 'Self-hosted Kokoro ONNX amortized estimate'),
          ('livekit_webrtc_transport', 'media', 'minute', 0.00400000, 'Self-hosted or managed SFU bandwidth estimate')
        ON CONFLICT (id) DO NOTHING
        """
    )

    # 8. Enable RLS on all tables and revoke anon/authenticated when those roles exist (Supabase).
    op.execute(
        """
        DO $$
        DECLARE
          t text;
          has_anon boolean;
          has_auth boolean;
        BEGIN
          SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname = 'anon') INTO has_anon;
          SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') INTO has_auth;
          FOR t IN
            SELECT tablename FROM pg_tables
            WHERE schemaname = 'vachaspati_private' AND tablename LIKE 'vachaspati_%'
          LOOP
            EXECUTE format('ALTER TABLE vachaspati_private.%I ENABLE ROW LEVEL SECURITY', t);
            IF has_anon THEN
              EXECUTE format('REVOKE ALL ON TABLE vachaspati_private.%I FROM anon', t);
            END IF;
            IF has_auth THEN
              EXECUTE format('REVOKE ALL ON TABLE vachaspati_private.%I FROM authenticated', t);
            END IF;
          END LOOP;
        END $$
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS vachaspati_private.vachaspati_provider_costs")
    op.execute("DROP TABLE IF EXISTS vachaspati_private.vachaspati_background_tasks")
    op.execute("DROP TABLE IF EXISTS vachaspati_private.vachaspati_tool_executions")
    op.execute("DROP TABLE IF EXISTS vachaspati_private.vachaspati_agent_tools")
    op.execute("DROP TABLE IF EXISTS vachaspati_private.vachaspati_agent_knowledge")
    op.execute("DROP TABLE IF EXISTS vachaspati_private.vachaspati_knowledge_chunks")
    op.execute("DROP TABLE IF EXISTS vachaspati_private.vachaspati_knowledge_sources")
    op.execute("DROP TABLE IF EXISTS vachaspati_private.vachaspati_voice_sessions")
    op.execute("DROP TABLE IF EXISTS vachaspati_private.vachaspati_credit_reservations")
    op.execute("ALTER TABLE vachaspati_private.vachaspati_service_incidents DROP COLUMN IF EXISTS public_visible")
