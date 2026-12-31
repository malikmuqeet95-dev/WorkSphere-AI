"""Validated internal service commands and API-safe result shapes."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)
]
Role = Literal["ADMIN", "EDITOR", "VIEWER", "MEMBER"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class View(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Pagination(Input):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class WorkspaceCreate(Input):
    name: Name
    description: str | None = Field(default=None, max_length=4000)


class WorkspaceUpdate(Input):
    name: Name | None = None
    description: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def valid_patch(self):
        if not self.model_fields_set:
            raise ValueError("Provide at least one update field")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("Workspace name cannot be null")
        return self


class WorkspaceView(View):
    id: UUID
    name: str
    description: str | None
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class MemberAdd(Input):
    email: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, to_lower=True, min_length=3, max_length=320
        ),
    ]
    role: Role = "VIEWER"


class MemberView(View):
    id: UUID
    workspace_id: UUID
    user_id: UUID
    role: Role
    created_at: datetime


class DocumentRegistration(Input):
    """Internal receipt: caller must have stored and checked the real bytes."""

    document_id: UUID
    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(max_length=100)
    size_bytes: int = Field(ge=1, le=20 * 1024 * 1024)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def allowed_metadata(self):
        name = self.filename
        if (
            not name.strip()
            or name != name.strip()
            or any(ch in "/\\:" or ord(ch) < 32 or ord(ch) == 127 for ch in name)
        ):
            raise ValueError("Invalid filename")
        extension = name.rpartition(".")[2].lower()
        allowed = {
            "png": {"image/png"},
            "jpeg": {"image/jpeg"},
            "jpg": {"image/jpeg"},
            "xlsx": {
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            },
            "pdf": {"application/pdf"},
            "docx": {
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            },
            "txt": {"text/plain"},
            "csv": {"text/csv", "application/csv"},
        }
        if self.mime_type not in allowed.get(extension, set()):
            raise ValueError("Unsupported extension or MIME type")
        return self


class DocumentView(View):
    id: UUID
    workspace_id: UUID
    uploaded_by: UUID
    filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    status: str
    index_generation: int
    created_at: datetime
    updated_at: datetime


class DocumentQueued(BaseModel):
    document_id: UUID
    job_id: UUID
    filename: str
    status: str


class DocumentDeletion(BaseModel):
    document_id: UUID
    status: Literal["DELETING"] = "DELETING"
