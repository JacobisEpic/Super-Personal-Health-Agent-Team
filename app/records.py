"""Read-only view of the synthetic Sebastien FHIR R4 bundle and its application model.

Callers authorize first. Records are filtered to the demo clock so STAR never shows a document from its own future."""
import base64
import json
from collections import Counter
from functools import cache
from pathlib import Path

from fastapi import HTTPException

from .access import MEMBERS, relationship

ROOT = Path(__file__).parent.parent
BUNDLE = ROOT / "data" / "sebastien_family_fhir_r4_bundle.json"
APPLICATION = ROOT / "data" / "sebastien_family_application.json"
PATIENTS = {"maya": "patient-maya-sebastien", "grace": "patient-grace-sebastien", "leo": "patient-leo-sebastien"}
PERSONS = {"person-001": "maya", "person-002": "grace", "person-003": "leo"}
DATES = ("effectiveDateTime", "issued", "date", "authoredOn", "occurrenceDateTime", "recordedDate", "onsetDateTime",
         "dateAsserted", "dateTime", "authoredOn")
FACILITY = ("serviceProvider", "custodian", "informationSource", "requester", "recorder", "asserter", "performer", "author",
            "managingOrganization", "organization")
MONITORING = [
    {"name": "Continuous glucose monitor", "examples": "Dexcom, FreeStyle Libre", "metrics": ["glucose"]},
    {"name": "Home blood pressure cuff", "examples": "Omron, Withings", "metrics": ["blood pressure", "pulse"]},
    {"name": "Bed or room sensor", "examples": "Sleep and night-time activity", "metrics": ["sleep", "night-time movement"]},
    {"name": "Pulse oximeter", "examples": "Spot or overnight SpO2", "metrics": ["oxygen saturation"]},
]


@cache
def bundle():
    if not BUNDLE.exists():
        return {}, {}
    data = json.loads(BUNDLE.read_text() or "{}")
    by_patient, orgs = {}, {}
    for entry in data.get("entry", []):
        r = entry["resource"]
        if r["resourceType"] == "Organization":
            orgs[f"Organization/{r['id']}"] = r["name"]
        ref = (r.get("subject") or r.get("patient") or r.get("for") or r.get("beneficiary") or {}).get("reference", "")
        if ref.startswith("Patient/"):
            by_patient.setdefault(ref.removeprefix("Patient/"), []).append(r)
    return by_patient, orgs


@cache
def application():
    return json.loads(APPLICATION.read_text()) if APPLICATION.exists() else {}


@cache
def encounters():
    return {r["id"]: r for found in bundle()[0].values() for r in found if r["resourceType"] == "Encounter"}


def when(r):
    for key in DATES:
        if r.get(key):
            return r[key]
    period = r.get("period") or r.get("effectivePeriod") or r.get("executionPeriod") or r.get("provision", {}).get("period")
    return (period or {}).get("start") or r.get("meta", {}).get("lastUpdated")


def facility(r):
    orgs = bundle()[1]
    for key in FACILITY:
        refs = r.get(key)
        for ref in refs if isinstance(refs, list) else [refs]:
            ref = (ref or {}).get("actor", ref) if isinstance(ref, dict) else {}
            if ref.get("reference") in orgs:
                return orgs[ref["reference"]]
    encounter = (r.get("encounter") or (r.get("context") or {}).get("encounter") or [{}])
    encounter = (encounter[0] if isinstance(encounter, list) else encounter).get("reference", "")
    if encounter.startswith("Encounter/"):
        host = encounters().get(encounter.removeprefix("Encounter/"))
        if host and host is not r:
            return facility(host)
    if r["resourceType"] == "Observation" and r.get("device"):
        return "Connected wearable"
    return None


def decoded(r):
    for content in r.get("content", []):
        data = content.get("attachment", {}).get("data")
        if data:
            return base64.b64decode(data).decode("utf-8")
    return None


def label(r):
    for key in ("code", "medicationCodeableConcept", "vaccineCode", "type"):
        value = r.get(key)
        value = value[0] if isinstance(value, list) and value else value
        if isinstance(value, dict) and value.get("text"):
            return value["text"]
    return r.get("title") or r.get("description") or r["resourceType"]


def visible(pid, clock):
    """The patient's resources dated at or before the demo clock (UTC ISO strings compare by instant prefix)."""
    found = bundle()[0].get(PATIENTS.get(pid, ""), [])
    return [r for r in found if (when(r) or "")[:10] <= clock[:10]]


def summary(pid, clock):
    items = visible(pid, clock)
    def row(r, **extra):
        return {"id": f"{r['resourceType']}/{r['id']}", "type": r["resourceType"], "title": label(r),
                "date": when(r), "facility": facility(r), **extra}
    documents = [row(r, title=(r.get("content") or [{}])[0].get("attachment", {}).get("title") or label(r),
                     kind=label(r), excerpt=(decoded(r) or "").split("\n\n", 1)[-1][:240])
                 for r in items if r["resourceType"] == "DocumentReference"]
    conditions = [row(r, status=((r.get("clinicalStatus") or {}).get("coding") or [{}])[0].get("code"))
                  for r in items if r["resourceType"] == "Condition"]
    medications = [row(r, status=r.get("status")) for r in items if r["resourceType"] in {"MedicationStatement", "MedicationRequest"}]
    encounters = [row(r, status=r.get("status")) for r in items if r["resourceType"] == "Encounter"]
    immunizations = [row(r) for r in items if r["resourceType"] == "Immunization"]
    observations = {}
    for r in sorted((r for r in items if r["resourceType"] == "Observation"), key=lambda r: when(r) or ""):
        q = r.get("valueQuantity")
        observations[label(r)] = row(r, count=observations.get(label(r), {}).get("count", 0) + 1,
                                     value=f"{q['value']} {q.get('unit', '')}".strip() if q else r.get("valueString"))
    facilities = Counter(facility(r) for r in items if facility(r))
    newest = lambda xs: sorted(xs, key=lambda x: x["date"] or "", reverse=True)
    return {"patient_id": PATIENTS.get(pid), "as_of": clock, "total": len(items),
            "classification": application().get("data_classification", {}).get("statement"),
            "facilities": [{"name": k, "count": v} for k, v in facilities.most_common()],
            "documents": newest(documents), "conditions": newest(conditions), "medications": newest(medications),
            "encounters": newest(encounters), "immunizations": newest(immunizations),
            "observations": newest(observations.values())}


def resource(pid, rid, clock):
    kind, _, key = rid.partition("/")
    found = next((r for r in visible(pid, clock) if r["resourceType"] == kind and r["id"] == key), None)
    if found is None:
        raise HTTPException(404, "Not found")
    return {"id": rid, "type": kind, "title": label(found), "date": when(found), "facility": facility(found),
            "text": decoded(found), "resource": found}


def admin(actor, devices):
    """Household administration filtered to what the acting user may see: their own grants and visible members."""
    app = application()
    me = next((k for k, v in PERSONS.items() if v == actor), None)
    viewable = {pid for pid in PATIENTS if relationship(actor, pid)}
    access = app.get("access_management", {})
    mine = lambda g: me and me in {g.get("grantee_person_id"), g.get("subject_person_id")}
    person = lambda key: MEMBERS.get(PERSONS.get(key), {}).get("display_name", key)
    orgs = bundle()[1]
    grants = [{**g, "grantee": person(g["grantee_person_id"]) if "grantee_person_id" in g else orgs.get(g.get("grantee"), g.get("grantee")),
               "subject": person(g["subject_person_id"])} for g in access.get("access_grants", []) if mine(g)]
    denied = [{**g, "grantee": person(g["grantee_person_id"]), "subject": person(g["subject_person_id"])}
              for g in access.get("denied_or_absent_access", []) if mine(g)]
    authority = [{**a, "subject": person(a["subject_person_id"]), "holder": person(a["holder_person_id"])}
                 for a in access.get("legal_authority_records", []) if me in {a["subject_person_id"], a["holder_person_id"]}]
    names = {f["facility_id"]: f for f in app.get("facilities", [])}
    links = [{**a, "person": person(a["person_id"]), "facility": names.get(a["facility_id"], {}).get("name")}
             for a in app.get("facility_associations", []) if PERSONS.get(a["person_id"]) in viewable]
    integrations = app.get("integrations", {})
    connected = [{"name": "Wearable (daily summary)", "person": person(i["person_id"]), "status": i["status"],
                  "metrics": i.get("metrics", []), "sync": i.get("sync_frequency"), "since": i.get("connected_at")}
                 for key in ("wearable", "myfitnesspal") if (i := integrations.get(key))
                 and PERSONS.get(i["person_id"]) in viewable]
    if connected and integrations.get("myfitnesspal") and len(connected) > 1:
        connected[1]["name"] = "MyFitnessPal (nutrition)"
    connected += devices
    tefca = integrations.get("tefca_individual_access", {})
    return {"in_dataset": me is not None, "classification": app.get("data_classification", {}).get("statement"),
            "principles": access.get("principles", []) if me else [], "grants": grants, "denied": denied,
            "legal_authority": authority,
            "revocation": access.get("revocation_capability", {}).get("effect") if me else None,
            "facilities": [{"name": f["name"], "type": f["type_description"] or f["type"],
                            "members": [a for a in links if a["facility_id"] == f["facility_id"]]}
                           for f in app.get("facilities", [])],
            "networks": [{"name": "TEFCA Individual Access Services", "status": "modeled", "description": tefca.get("description"),
                          "note": tefca.get("boundary_note")}] if tefca else [],
            "monitoring": connected, "available": MONITORING}
