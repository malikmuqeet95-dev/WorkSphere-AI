from app.db.base import Base
from app.models.enums import (
    AgentRunStatus,
    ApprovalStatus,
    DocumentStatus,
    WorkspaceRole,
)


def test_constraint_naming_convention():
    convention = Base.metadata.naming_convention

    assert "pk" in convention
    assert "fk" in convention
    assert "uq" in convention
    assert "ix" in convention
    assert "ck" in convention


def test_workspace_roles():
    assert {role.value for role in WorkspaceRole} == {
        "ADMIN",
        "EDITOR",
        "VIEWER",
    }


def test_document_states():
    assert {status.value for status in DocumentStatus} == {
        "PENDING",
        "PROCESSING",
        "READY",
        "FAILED",
        "DELETING",
    }


def test_agent_approval_states():
    assert AgentRunStatus.AWAITING_APPROVAL.value == "AWAITING_APPROVAL"

    assert ApprovalStatus.APPROVED.value == "APPROVED"
    assert ApprovalStatus.REJECTED.value == "REJECTED"
