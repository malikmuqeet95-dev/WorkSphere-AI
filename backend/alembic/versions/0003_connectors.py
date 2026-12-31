"""Workspace-managed encrypted document sources."""

import sqlalchemy as sa

from alembic import op

revision = "0003_connectors"
down_revision = "0002_product"


def upgrade():
    op.execute("""CREATE TABLE connectors(
    id uuid CONSTRAINT pk_connectors PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    workspace_id uuid NOT NULL
    CONSTRAINT fk_connectors_workspace_id_workspaces REFERENCES workspaces(id),
    owner_id uuid NOT NULL CONSTRAINT fk_connectors_owner_id_users REFERENCES users(id),
    provider varchar(12) NOT NULL,
    remote_id varchar(160) NOT NULL,
    sealed text NOT NULL,
    revision varchar(200),
    document_id uuid,
    status varchar(40) NOT NULL, scheduled boolean NOT NULL,
    next_run timestamptz NOT NULL,
    lease uuid,
    failures integer NOT NULL,
    CONSTRAINT uq_connector_source UNIQUE(workspace_id,provider,remote_id))""")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT FROM connectors)")):
        raise RuntimeError("Disconnect sources before downgrade")
    op.drop_table("connectors")
