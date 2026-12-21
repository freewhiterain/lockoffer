"""Move offers out of shared preferences without exposing private legacy data."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "71b4ca65d83e"
down_revision = "a63c9170de45"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "offer_weights",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.create_table(
        "offers",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "application_id", sa.Uuid(), sa.ForeignKey("applications.id", ondelete="SET NULL")
        ),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_offers_user_id", "offers", ["user_id"])
    op.create_index("ix_offers_application_id", "offers", ["application_id"])
    _move_items()
    _move_weights_and_clean_preferences()


def _move_items() -> None:
    # A copied blob may reuse a UUID within or across accounts. Keep every row
    # but let only its first occurrence claim the old primary key.
    op.execute(
        """
        WITH parsed AS (
            SELECT u.id AS owner, item, position,
                   CASE WHEN pg_input_is_valid(item->>'id', 'uuid')
                        THEN (item->>'id')::uuid END AS old_id,
                   CASE WHEN pg_input_is_valid(item->>'application_id', 'uuid')
                        THEN (item->>'application_id')::uuid END AS link,
                   CASE WHEN pg_input_is_valid(item->>'created_at', 'timestamptz')
                        THEN (item->>'created_at')::timestamptz END AS created
            FROM users u
            CROSS JOIN LATERAL jsonb_array_elements(
                CASE WHEN jsonb_typeof(preferences #> '{__lockoffer_offers,items}') = 'array'
                     THEN preferences #> '{__lockoffer_offers,items}' ELSE '[]'::jsonb END
            ) WITH ORDINALITY AS items(item, position)
            WHERE jsonb_typeof(item) = 'object'
        )
        INSERT INTO offers (id, user_id, application_id, details, created_at)
        SELECT CASE WHEN old_id IS NOT NULL AND
                         row_number() OVER (PARTITION BY old_id ORDER BY owner, position) = 1
                    THEN old_id ELSE gen_random_uuid() END,
               owner, a.id, item - 'id' - 'created_at' - 'application_id',
               -- PostgreSQL can store dates beyond Python's datetime range.
               CASE WHEN created >= '0001-01-01 00:00:00+00'
                     AND created < '10000-01-01 00:00:00+00'
                    THEN created ELSE now() END
        FROM parsed LEFT JOIN applications a ON a.id = link AND a.user_id = owner
        """
    )


def _move_weights_and_clean_preferences() -> None:
    # Only remove recognized data. Unexpected payloads stay under the same
    # reserved (non-public) key and never leak into ordinary preferences.
    op.execute(
        """
        WITH source AS (
            SELECT id, preferences->'__lockoffer_offers' AS blob
            FROM users WHERE jsonb_typeof(preferences) = 'object'
                         AND preferences ? '__lockoffer_offers'
        ), extracted AS (
            SELECT id, blob,
                   CASE WHEN jsonb_typeof(blob->'weights') = 'object'
                        THEN blob->'weights' END AS weights,
                   CASE WHEN jsonb_typeof(blob->'items') = 'array'
                        THEN NULLIF(jsonb_path_query_array(blob->'items',
                            '$[*] ? (@.type() != "object" && @.type() != "null")'), '[]'::jsonb)
                        ELSE NULLIF(blob->'items', 'null'::jsonb) END AS invalid_items
            FROM source
        ), unpacked AS (
            SELECT id, COALESCE(weights, '{}'::jsonb) AS weights,
                   CASE
                     WHEN blob = 'null'::jsonb THEN '{}'::jsonb
                     WHEN jsonb_typeof(blob) <> 'object'
                     THEN jsonb_build_object('unparsed', blob)
                     WHEN invalid_items IS NOT NULL
                       OR jsonb_typeof(blob->'weights') NOT IN ('object', 'null')
                     THEN jsonb_build_object('unparsed',
                         (CASE WHEN weights IS NULL THEN blob ELSE blob - 'weights' END) - 'items'
                         || CASE WHEN invalid_items IS NULL THEN '{}'::jsonb
                                 ELSE jsonb_build_object('items', invalid_items) END)
                     ELSE blob - 'items' - 'weights'
                   END AS remainder
            FROM extracted
        )
        UPDATE users u SET offer_weights = weights,
            preferences = CASE WHEN remainder = '{}'::jsonb
                THEN preferences - '__lockoffer_offers'
                ELSE jsonb_set(preferences, '{__lockoffer_offers}', remainder) END
        FROM unpacked WHERE u.id = unpacked.id
        """
    )


def downgrade() -> None:
    op.execute(
        """
        WITH grouped AS (
            SELECT user_id, jsonb_agg(
                details || jsonb_build_object('id', id, 'created_at', created_at)
                        || CASE WHEN application_id IS NULL THEN '{}'::jsonb
                                ELSE jsonb_build_object('application_id', application_id) END
                ORDER BY created_at, id
            ) AS items
            FROM offers GROUP BY user_id
        ), restored AS (
            SELECT u.id, jsonb_build_object(
                'items', COALESCE(g.items, '[]'::jsonb), 'weights', u.offer_weights
            ) AS blob
            FROM users u LEFT JOIN grouped g ON u.id = g.user_id
            WHERE g.user_id IS NOT NULL OR u.offer_weights <> '{}'::jsonb
        )
        UPDATE users u SET preferences = jsonb_set(preferences, '{__lockoffer_offers}',
            COALESCE(preferences->'__lockoffer_offers', '{}'::jsonb) || restored.blob)
        FROM restored WHERE u.id = restored.id
        """
    )
    op.drop_table("offers")
    op.drop_column("users", "offer_weights")
