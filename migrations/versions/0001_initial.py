"""Initial schema: 8 tables in 3NF.

Revision ID: 0001
Revises:
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def created_at():
    return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    # btree_gist lets one EXCLUDE constraint combine "same room" (=) with "time ranges overlap" (&&).
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    op.create_table(
        "users",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(100), nullable=False),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("role", sa.String(16), nullable=False, server_default="student"),
        created_at(),
        sa.CheckConstraint("role IN ('student', 'admin')", name="ck_users_role"),
        sa.CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
    )

    op.create_table(
        "buildings",
        sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("address", sa.String(255), nullable=False),
    )

    op.create_table(
        "equipment",
        sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
        sa.Column("name", sa.String(50), nullable=False, unique=True),
    )

    op.create_table(
        "rooms",
        sa.Column("id", sa.Integer, sa.Identity(), primary_key=True),
        sa.Column("building_id", sa.Integer, sa.ForeignKey("buildings.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("capacity", sa.Integer, nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("building_id", "name", name="uq_rooms_building_name"),
        sa.CheckConstraint("capacity BETWEEN 1 AND 1000", name="ck_rooms_capacity"),
    )
    op.create_index("ix_rooms_building_id", "rooms", ["building_id"])

    op.create_table(
        "room_equipment",
        sa.Column("room_id", sa.Integer, sa.ForeignKey("rooms.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("equipment_id", sa.Integer, sa.ForeignKey("equipment.id", ondelete="RESTRICT"), primary_key=True),
    )

    op.create_table(
        "bookings",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("room_id", sa.Integer, sa.ForeignKey("rooms.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("attendees", sa.Integer, nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        created_at(),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("ends_at > starts_at", name="ck_bookings_time_order"),
        sa.CheckConstraint("attendees >= 1", name="ck_bookings_attendees"),
        sa.CheckConstraint("status IN ('ACTIVE', 'CANCELLED')", name="ck_bookings_status"),
        sa.CheckConstraint("(status = 'CANCELLED') = (cancelled_at IS NOT NULL)", name="ck_bookings_cancelled_at"),
    )
    # The last line of defence against double booking: two ACTIVE bookings of the same room
    # can never have overlapping [starts_at, ends_at) ranges, whatever the application does.
    op.execute("""
        ALTER TABLE bookings ADD CONSTRAINT ex_bookings_no_overlap
        EXCLUDE USING gist (room_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&)
        WHERE (status = 'ACTIVE')
    """)
    op.create_index("ix_bookings_user_starts", "bookings", ["user_id", "starts_at"])   # "my bookings"
    op.create_index("ix_bookings_room_starts", "bookings", ["room_id", "starts_at"])   # room schedule

    op.create_table(
        "idempotency_keys",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("status_code", sa.Integer),
        sa.Column("response_body", JSONB),
        created_at(),
        sa.UniqueConstraint("user_id", "key", name="uq_idempotency_user_key"),
    )

    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("actor_id", UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=False),
        sa.Column("details", JSONB),
        created_at(),
    )
    op.create_index("ix_audit_created_at", "audit_log", ["created_at"])


def downgrade() -> None:
    for table in ("audit_log", "idempotency_keys", "bookings", "room_equipment", "rooms", "equipment", "buildings",
                  "users"):
        op.drop_table(table)
