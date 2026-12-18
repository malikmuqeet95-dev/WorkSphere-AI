# WorkSphere AI — Users, Roles and Use Cases

## 1. Target Customers

Small and medium-sized organizations requiring intelligent
internal knowledge management and workflow automation.

Potential customers include:

- Software companies
- Human resources departments
- IT support teams
- Educational institutions
- Professional services organizations

The MVP demonstration will use a fictional software company
and non-confidential sample business documents.

## 2. User Types

### Guest

An unauthenticated visitor.

Permissions:

- View public pages
- Register an account
- Log in

Guests cannot access protected application resources.

### Workspace Member

An authenticated user with membership in a workspace.

Permissions:

- Access authorized workspace documents
- Search organizational knowledge
- Use conversational AI
- View and manage own conversations
- Generate document summaries
- Generate business reports
- Prepare internal requests
- Approve own proposed AI actions
- View own workflow history

### Workspace Administrator

An authenticated user with administrative permissions
within a specific workspace.

Includes member permissions, plus:

- Manage workspace settings
- Manage workspace memberships
- Upload and delete documents
- Monitor document processing
- Review workspace workflow audit history
- Monitor workspace AI usage

## 3. Role Model

Stored workspace roles:

- ADMIN
- MEMBER

Guest is an authentication state, not a stored role.

An authenticated user can create a workspace and becomes
its administrator.

Roles are assigned per workspace, not globally.

A user may have different roles in different workspaces.

## 4. Workspace Isolation

Every protected resource must belong to a workspace.

Authorization must be enforced across:

- Backend API endpoints
- Relational database queries
- Vector database retrieval
- Object storage access
- Conversation history
- Workflow execution
- Cache keys
- Usage and audit records

Cross-workspace access is prohibited.

## 5. Business Use Cases

### UC-01: Account and Workspace Setup

Actor: Authenticated user

Goal: Create an organizational workspace.

Expected result:
Workspace exists and creator receives ADMIN membership.

### UC-02: Workspace Member Management

Actor: Administrator

Goal: Add an existing registered user to the workspace.

Expected result:
Authorized workspace membership is created.

### UC-03: Knowledge Base Management

Actor: Administrator

Goal: Upload and manage business documents.

Expected result:
Valid documents are stored, processed, and indexed.

### UC-04: Intelligent Knowledge Search

Actor: Member or administrator

Goal: Find relevant organizational information.

Expected result:
Relevant authorized documents and passages are returned.

### UC-05: Conversational RAG

Actor: Member or administrator

Goal: Ask questions about organizational knowledge.

Expected result:
Grounded AI response with supporting citations.

### UC-06: Document Summarization

Actor: Member or administrator

Goal: Generate a structured document summary.

Expected result:
Summary is generated from authorized document content.

### UC-07: Business Report Generation

Actor: Member or administrator

Goal: Generate a structured business report.

Expected result:
Evidence-grounded report is returned and recorded.

### UC-08: Internal Request Automation

Actor: Member or administrator

Goal: Create an internal business request using AI.

Expected result:
Request is prepared, validated, approved, and persisted.

No state-changing tool executes without required approval.

### UC-09: Conversation Management

Actor: Member or administrator

Goal: Continue previous AI conversations.

Expected result:
Authorized conversation history is restored.

### UC-10: AI Usage Administration

Actor: Administrator

Goal: Review AI operational metrics.

Expected result:
Workspace-scoped usage and workflow metrics are displayed.

## 6. Authorization Principles

- Deny access by default.
- Apply least privilege.
- Validate workspace membership.
- Enforce permissions on the backend.
- Never rely on frontend authorization alone.
- Never trust an LLM to enforce authorization.
- Require approval for state-changing agent actions.
- Record important workflow actions for auditing.

## 7. MVP Simplifications

- Two workspace roles only.
- Administrators manage document uploads and deletion.
- Members access documents within their workspace.
- Users can access only their own private conversations.
- Administrators receive workspace usage metrics,
  not unrestricted access to private conversations.
- Membership management uses existing registered users.
- Internal requests remain inside WorkSphere AI.
- No external HR, IT, or email integration in v1.0.

## 8. Document Status

Version: 1.0
Phase: Phase 1
Status: Proposed baseline pending verification
