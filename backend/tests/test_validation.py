"""Fast, offline validation tests for the new service contracts."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.workspace import (
    DocumentRegistration,
    MemberAdd,
    Pagination,
    WorkspaceCreate,
    WorkspaceUpdate,
)


def receipt(**overrides):
    values = dict(
        document_id=uuid4(),
        filename="handbook.pdf",
        mime_type="application/pdf",
        size_bytes=10,
        sha256="a" * 64,
    )
    return DocumentRegistration(**(values | overrides))


def test_workspace_name_trimmed():
    assert WorkspaceCreate(name=" Team ").name == "Team"


@pytest.mark.parametrize("name", ["", "    ", "a" * 151])
def test_workspace_name_invalid(name):
    with pytest.raises(ValidationError):
        WorkspaceCreate(name=name)


@pytest.mark.parametrize("payload", [{}, {"name": None}, {"created_by": str(uuid4())}])
def test_invalid_workspace_patch(payload):
    with pytest.raises(ValidationError):
        WorkspaceUpdate(**payload)


def test_clear_description():
    assert WorkspaceUpdate(description=None).model_dump(exclude_unset=True) == {
        "description": None
    }


@pytest.mark.parametrize("values", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
def test_pagination_bounds(values):
    with pytest.raises(ValidationError):
        Pagination(**values)


def test_member_normalization():
    assert MemberAdd(email=" Example@Example.com ").email == "example@example.com"


def test_invalid_member_role():
    with pytest.raises(ValidationError):
        MemberAdd(email="example@example.com", role="OWNER")


@pytest.mark.parametrize(
    "overrides",
    [
        {"filename": "../document.pdf"},
        {"filename": "folder\\document.pdf"},
        {"filename": "doc.exe"},
        {"mime_type": "text/plain"},
        {"size_bytes": 0},
        {"size_bytes": 20 * 1024 * 1024 + 1},
        {"sha256": "invalid"},
        {"filename": " doc.pdf"},
        {"filename": "doc\n.pdf"},
    ],
)
def test_invalid_document_metadata(overrides):
    with pytest.raises(ValidationError):
        receipt(**overrides)


def test_document_id_and_receipt_valid():
    assert receipt().filename == "handbook.pdf"


def test_document_metadata_forbids_storage_key_override():
    with pytest.raises(ValidationError):
        receipt(storage_key="another/workspace/secret")
