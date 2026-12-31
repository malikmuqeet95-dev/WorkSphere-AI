"""Productivity extension. Refuse a lossy or privilege-widening rollback."""

import sqlalchemy as sa

from alembic import op

revision = "0002_product"
down_revision = "0001_phase4"


def upgrade():
    op.execute(
        "ALTER TABLE workspace_members DROP CONSTRAINT ck_workspace_members_role_values"
    )
    op.execute(
        "ALTER TABLE workspace_members ADD COLUMN "
        "legacy_limits BOOLEAN NOT NULL DEFAULT false"
    )
    op.execute(
        "UPDATE workspace_members SET role='EDITOR',"
        "legacy_limits=true WHERE role='MEMBER'"
    )
    op.execute("ALTER TABLE workspace_members ALTER COLUMN role SET DEFAULT 'VIEWER'")
    op.execute(
        "ALTER TABLE workspace_members ADD CONSTRAINT "
        "ck_workspace_members_role_values CHECK(role IN ('ADMIN','EDITOR','VIEWER'))"
    )
    op.execute("""CREATE TABLE invitations (
        id uuid PRIMARY KEY,created_at timestamptz NOT NULL DEFAULT now(),
        workspace_id uuid NOT NULL CONSTRAINT
        fk_invitations_workspace_id_workspaces REFERENCES workspaces(id),
        invited_by uuid NOT NULL CONSTRAINT fk_invitations_invited_by_users
        REFERENCES users(id),
        email varchar(320) NOT NULL,role varchar(20) NOT NULL,
        digest char(64) NOT NULL CONSTRAINT uq_invitations_digest UNIQUE,
        expires_at timestamptz NOT NULL,closed_at timestamptz,
        CONSTRAINT ck_invitations_role_values CHECK(role IN
        ('ADMIN','EDITOR','VIEWER')))""")
    op.execute("CREATE INDEX ix_invitations_workspace_id ON invitations(workspace_id)")

    op.execute("""ALTER TABLE documents ADD COLUMN series_id uuid NOT NULL
    DEFAULT gen_random_uuid(),
    ADD COLUMN version integer NOT NULL DEFAULT 1, ADD COLUMN is_current
        boolean NOT NULL DEFAULT true,
    ADD CONSTRAINT uq_document_revision UNIQUE(workspace_id,series_id,version)""")
    op.execute(
        "CREATE UNIQUE INDEX uq_current_document ON "
        "documents(workspace_id,series_id) WHERE is_current"
    )

    op.execute("""CREATE TABLE feedback(
        id uuid PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),workspace_id uuid NOT NULL,
        message_id uuid NOT NULL,user_id uuid NOT NULL CONSTRAINT
        fk_feedback_user_id_users REFERENCES users(id),
        rating varchar(4) NOT NULL,category varchar(60),correction text,review
        varchar(16) NOT NULL DEFAULT 'NEW',
        CONSTRAINT fk_feedback_message FOREIGN KEY(workspace_id,message_id)
        REFERENCES messages(workspace_id,id) ON DELETE CASCADE,
        CONSTRAINT uq_feedback_rating UNIQUE(user_id,message_id),
        CONSTRAINT ck_feedback_rating_values CHECK(rating IN ('UP','DOWN')),
        CONSTRAINT ck_feedback_review_values CHECK(review IN
        ('NEW','CANDIDATE','DISMISSED')))""")


def downgrade():
    if op.get_bind().scalar(
        sa.text("""SELECT EXISTS(SELECT FROM feedback) OR EXISTS(
        SELECT FROM documents WHERE
        version>1) OR EXISTS(SELECT FROM invitations)
    OR EXISTS(SELECT FROM workspace_members WHERE role='VIEWER' OR
        (role='EDITOR' AND NOT legacy_limits))""")
    ):
        raise RuntimeError("Back up and reconcile extension data before downgrade")
    op.execute(
        "ALTER TABLE documents DROP COLUMN version,DROP "
        "COLUMN series_id,DROP COLUMN is_current"
    )
    op.drop_table("feedback")
    op.drop_table("invitations")
    op.execute(
        "ALTER TABLE workspace_members DROP CONSTRAINT ck_workspace_members_role_values"
    )
    op.execute("UPDATE workspace_members SET role='MEMBER' WHERE role='EDITOR'")
    op.execute("ALTER TABLE workspace_members ALTER COLUMN role SET DEFAULT 'MEMBER'")
    op.execute("ALTER TABLE workspace_members DROP COLUMN legacy_limits")
    op.execute(
        "ALTER TABLE workspace_members ADD CONSTRAINT "
        "ck_workspace_members_role_values CHECK(role IN ('ADMIN','MEMBER'))"
    )
