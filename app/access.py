"""Household identities and the single authorization policy for patient data.

Every patient-scoped route, chat, tool and agent operation calls `authorize` before reading patient context.
A grant lists separate permissions: "view" reads a record, "act" approves or submits requests on the patient's behalf.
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
    "maya": {"display_name": "Maya Sebastien", "role": "account_owner", "household_id": "sebastien"},
    "grace": {"display_name": "Grace Sebastien", "role": "care_recipient", "household_id": "sebastien"},
    "leo": {"display_name": "Leo Sebastien", "role": "child_member", "household_id": "sebastien"},
    "sarah": {"display_name": "Sarah Morgan", "role": "account_owner", "household_id": "morgan"},
    "daniel": {"display_name": "Daniel Morgan", "role": "adult_member", "household_id": "morgan"},
    "emma": {"display_name": "Emma Morgan", "role": "child_member", "household_id": "morgan"},
    "ruth": {"display_name": "Ruth Alvarez", "role": "care_recipient", "household_id": "morgan"},
}

VIEW, ACT = "view", "act"
# (acting user, patient) -> (relationship, permissions). Self-access with both permissions is implicit.
# Grants are explicit: account ownership never implies access to another adult's record, and view never implies act.
GRANTS = {
    ("maya", "grace"): ("authorized_caregiver", {VIEW, ACT}),
    ("maya", "leo"): ("parent_guardian", {VIEW, ACT}),
    ("sarah", "emma"): ("parent_guardian", {VIEW, ACT}),
    ("daniel", "emma"): ("parent_guardian", {VIEW, ACT}),
    ("sarah", "ruth"): ("authorized_caregiver", {VIEW}),
}
# Roles that may receive grants. Children can never act on another member's record.
GRANTABLE_ROLES = {"account_owner", "adult_member"}

# Words a member may use to refer to someone else, used only to refuse or redirect chat requests.
ALIASES = {
    "maya": {"grandma": "grace", "grandmother": "grace", "nana": "grace", "son": "leo"},
    "grace": {"granddaughter": "maya", "grandson": "leo"},
    "leo": {"mom": "maya", "mommy": "maya", "mother": "maya", "grandma": "grace", "grandmother": "grace", "nana": "grace"},
    "sarah": {"mom": "ruth", "mother": "ruth", "daughter": "emma", "husband": "daniel"},
    "daniel": {"wife": "sarah", "daughter": "emma", "mother-in-law": "ruth"},
    "emma": {"mom": "sarah", "mommy": "sarah", "mother": "sarah", "dad": "daniel", "daddy": "daniel",
             "father": "daniel", "grandma": "ruth", "grandmother": "ruth", "abuela": "ruth"},
    "ruth": {"daughter": "sarah", "son-in-law": "daniel", "granddaughter": "emma"},
}

DENIED = "This acting user is not authorized for the requested profile."
ACT_DENIED = "This acting user may view this profile but is not authorized to act on the patient's behalf."


def grant(actor, pid):
    """Return (relationship, permissions) or None. This is the whole permission matrix."""
    if actor not in MEMBERS or pid not in MEMBERS:
        return None
    if actor == pid:
        return "self", {VIEW, ACT}
    if MEMBERS[actor]["role"] not in GRANTABLE_ROLES:
        return None
    return GRANTS.get((actor, pid))


def relationship(actor, pid):
    return (grant(actor, pid) or (None,))[0]


def permissions(actor, pid):
    return sorted((grant(actor, pid) or (None, set()))[1])


def authorize(actor, pid, need=VIEW):
    if pid not in MEMBERS:
        raise HTTPException(404, "Unknown demo profile")
    if actor not in MEMBERS:
        raise HTTPException(401, "Send a known X-Acting-User")
    found = grant(actor, pid)
    if found is None:
        raise HTTPException(403, DENIED)
    if need not in found[1]:
        raise HTTPException(403, ACT_DENIED)
    return actor


def acting_user(x_acting_user: str | None = Header(default=None)):
    """FastAPI dependency. Missing identity is handled by the app's HOUSEHOLD_AUTH mode; unknown identity always fails."""
    if x_acting_user is not None and x_acting_user not in MEMBERS:
        raise HTTPException(401, "Unknown acting user")
    return x_acting_user


def household_view(actor):
    home = MEMBERS[actor]["household_id"]
    return {
        "acting_user": {"id": actor, **MEMBERS[actor], "role_description": ROLES[MEMBERS[actor]["role"]]},
        "roles": ROLES,
        "profiles": [{"id": pid, **member, "relationship": relationship(actor, pid), "permissions": permissions(actor, pid),
                      "access": "allowed" if relationship(actor, pid) else "restricted"}
                     for pid, member in MEMBERS.items() if member["household_id"] == home],
    }


def mentioned_members(actor, message):
    """Household members other than the acting user named in a message, by first name or relationship word."""
    text = message.lower()
    found = {pid for pid, m in MEMBERS.items() if re.search(rf"\b{m['display_name'].split()[0].lower()}\b", text)}
    found |= {pid for word, pid in ALIASES.get(actor, {}).items() if re.search(rf"\b{re.escape(word)}['’]?s?\b", text)}
    return found - {actor}
