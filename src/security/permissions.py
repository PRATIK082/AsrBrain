"""Role and permission definitions (Slice 1 roles + platform member roles)."""
from __future__ import annotations

# Slice 1 workspace roles, kept so existing memberships and endpoints keep working.
LEGACY_ROLES = ("owner", "admin", "member", "viewer")
# Platform member roles (specs/001-ai-brain-platform/data-model.md Member.role).
PLATFORM_ROLES = ("viewer", "editor", "approver", "admin")
# Every role accepted by the permission checks ("owner" is the deployment superuser).
ROLES = ("owner", "admin", "approver", "editor", "member", "viewer")

# Platform capability ladder: viewer < editor < approver < admin. ``owner`` is the
# deployment-level superuser and ``member`` is the Slice 1 equivalent of ``editor``.
ROLE_RANK = {"viewer": 0, "editor": 1, "approver": 2, "admin": 3, "owner": 4}
ROLE_EQUIVALENTS = {"member": "editor"}

PERMISSIONS = {
    "workspace.read": {"owner", "admin", "member", "viewer", "editor", "approver"},
    "workspace.manage": {"owner"},
    "members.manage": {"owner", "admin"},
    "collection.create": {"owner", "admin", "member", "editor", "approver"},
    "collection.read": {"owner", "admin", "member", "viewer", "editor", "approver"},
    "collection.update": {"owner", "admin", "member", "editor", "approver"},
    "collection.delete": {"owner", "admin"},
    "document.upload": {"owner", "admin", "member", "editor", "approver"},
    "document.read": {"owner", "admin", "member", "viewer", "editor", "approver"},
    "document.delete": {"owner", "admin"},
    "conversation.create": {"owner", "admin", "member", "editor", "approver"},
    "conversation.read": {"owner", "admin", "member", "viewer", "editor", "approver"},
    "conversation.share": {"owner", "admin", "member", "editor", "approver"},
    "audit.read": {"owner", "admin"},
    "proposal.read": {"owner", "admin", "member", "viewer", "editor", "approver"},
    "proposal.create": {"owner", "admin", "member", "editor", "approver"},
    "proposal.approve": {"owner", "admin", "approver"},
}


def is_valid_role(role: str) -> bool:
    return role in ROLES


def normalize_role(role: str) -> str:
    """Map a legacy role onto its platform-ladder equivalent."""
    return ROLE_EQUIVALENTS.get(role, role)


def role_at_least(role: str, minimum: str) -> bool:
    """True when ``role`` ranks at or above ``minimum`` on the platform ladder."""
    current = ROLE_RANK.get(normalize_role(role))
    required = ROLE_RANK.get(normalize_role(minimum))
    if current is None or required is None:
        return False
    return current >= required


def permissions_for(role: str) -> set[str]:
    return {name for name, allowed in PERMISSIONS.items() if role in allowed}


def has_permission(role: str, permission: str) -> bool:
    allowed = PERMISSIONS.get(permission, set())
    return role in allowed


def require_role(role: str, permission: str) -> None:
    if not has_permission(role, permission):
        raise PermissionError(f"role {role!r} lacks permission {permission!r}")
