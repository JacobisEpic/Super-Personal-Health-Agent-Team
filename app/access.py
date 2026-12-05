"""Household identities and the single authorization policy for patient data.

Every patient-scoped route, chat and agent operation calls `authorize` before reading patient context.
Identities and grants are synthetic and preconfigured; there is no real authentication.
"""
import re

from fastapi import Header, HTTPException

ROLES = {
    "account_owner": "Account Owner: manages the household account; may read only their own record plus explicit grants.",
    "adult_member": "Adult Member: may read their own record plus dependents or care recipients granted to them.",
    "child_member": "Child Member: may read only their own record.",
    "care_recipient": "Care Recipient: may read their own record and may grant access to a caregiver.",
}

MEMBERS = {
    "sarah": {"display_name": "Sarah Morgan", "role": "account_owner"},
    "daniel": {"display_name": "Daniel Morgan", "role": "adult_member"},
    "emma": {"display_name": "Emma Morgan", "role": "child_member"},
    "ruth": {"display_name": "Ruth Alvarez", "role": "care_recipient"},
}

# (acting user, patient) -> relationship. Self-access is implicit for every member.
# Grants are explicit: account ownership never implies access to another adult's record.
GRANTS = {
    ("sarah", "emma"): "parent_guardian",
    ("daniel", "emma"): "parent_guardian",
    ("sarah", "ruth"): "authorized_caregiver",
}
# Roles that may receive grants. Children can never act on another member's record.
GRANTABLE_ROLES = {"account_owner", "adult_member"}

# Words a member may use to refer to someone else, used only to refuse or redirect chat requests.
ALIASES = {
    "sarah": {"mom": "ruth", "mother": "ruth", "daughter": "emma", "husband": "daniel"},
    "daniel": {"wife": "sarah", "daughter": "emma", "mother-in-law": "ruth"},
    "emma": {"mom": "sarah", "mommy": "sarah", "mother": "sarah", "dad": "daniel", "daddy": "daniel",
             "father": "daniel", "grandma": "ruth", "grandmother": "ruth", "abuela": "ruth"},
    "ruth": {"daughter": "sarah", "son-in-law": "daniel", "granddaughter": "emma"},
}

DENIED = "This acting user is not authorized for the requested profile."


def relationship(actor, pid):
    """Return the relationship that authorizes access, or None. This is the whole permission matrix."""
    if actor not in MEMBERS or pid not in MEMBERS:
        return None
    if actor == pid:
        return "self"
    if MEMBERS[actor]["role"] not in GRANTABLE_ROLES:
        return None
    return GRANTS.get((actor, pid))


def authorize(actor, pid):
    if pid not in MEMBERS:
        raise HTTPException(404, "Unknown demo profile")
    if relationship(actor, pid) is None:
        raise HTTPException(403, DENIED)
    return actor


def acting_user(x_acting_user: str | None = Header(default=None)):
    """FastAPI dependency. Without the header, legacy clients act as the patient in the URL (self-access)."""
    if x_acting_user is not None and x_acting_user not in MEMBERS:
        raise HTTPException(401, "Unknown acting user")
    return x_acting_user


def household_view(actor):
    return {
        "acting_user": {"id": actor, **MEMBERS[actor], "role_description": ROLES[MEMBERS[actor]["role"]]},
        "roles": ROLES,
        "profiles": [{"id": pid, **member, "relationship": relationship(actor, pid),
                      "access": "allowed" if relationship(actor, pid) else "restricted"}
                     for pid, member in MEMBERS.items()],
    }


def mentioned_members(actor, message):
    """Household members other than the acting user named in a message, by first name or relationship word."""
    text = message.lower()
    found = {pid for pid, m in MEMBERS.items() if re.search(rf"\b{m['display_name'].split()[0].lower()}\b", text)}
    found |= {pid for word, pid in ALIASES.get(actor, {}).items() if re.search(rf"\b{re.escape(word)}['’]?s?\b", text)}
    return found - {actor}
