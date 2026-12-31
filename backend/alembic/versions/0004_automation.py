"""Immutable workflow versions, execution leases, grants and events."""

import sqlalchemy as sa

from alembic import op

revision = "0004_automation"
down_revision = "0003_connectors"


def upgrade():
    op.execute("""CREATE TABLE automations(
      id uuid CONSTRAINT pk_automations PRIMARY KEY,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      workspace_id uuid NOT NULL CONSTRAINT fk_automations_workspace_id_workspaces
       REFERENCES workspaces(id),
      owner_id uuid NOT NULL CONSTRAINT fk_automations_owner_id_users
       REFERENCES users(id),
      kind varchar(20) NOT NULL,key varchar(180) NOT NULL,status varchar(24) NOT NULL,
      data jsonb NOT NULL,due timestamptz,
      CONSTRAINT uq_automation_key UNIQUE(workspace_id,kind,key))""")
    op.create_index("ix_automation_due", "automations", ["kind", "status", "due"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT FROM automations)")):
        raise RuntimeError("Archive automation history before rollback")
    op.drop_table("automations")
