SEBASTIEN FAMILY HEALTH COMPANION: SYNTHETIC DEMONSTRATION DATASET
Version 1.0.0, generated 2026-12-05

======================================================================
SYNTHETIC DATA DISCLAIMER
======================================================================
Every clinical record, encounter, observation, medication, diagnosis,
consent, audit event and care facility event in this dataset is
FICTIONAL and SYNTHETIC. It was generated for hackathon demonstration
and software prototyping only. Nothing here is a verified fact about
any real person, including anyone who shares these names or the
supplied demographics. Never use this data for clinical decisions.

Every FHIR resource carries:
  meta.security = v3-ActReason HTEST ("test health data")
  meta.tag      = synthetic-fictional
Every DocumentReference attachment begins with a synthetic banner,
and every medication record is labeled as a synthetic demo record.

======================================================================
FILES
======================================================================
sebastien_family_fhir_r4_bundle.json
  FHIR R4 Bundle (type "collection"), 1056 resources. fullUrls use
  base https://demo.sebastien-family.example/fhir; internal references
  are relative (ResourceType/id) and all resolve inside the bundle.

sebastien_family_application.json
  Application layer model: household, roles, person and facility
  associations, Grace's residential history and care transitions,
  access management (ownership vs consent vs delegation vs legal
  authority), grants, revocation, TEFCA architecture, wearable and
  MyFitnessPal integrations, workflows, VoiceAI calls, open care
  gaps, agentic demo prompts, the full audit trail, and longitudinal
  series (daily wearable, daily nutrition, headache diary, monthly
  trends, Leo's growth, Leo's immunizations).

sebastien_family_people.csv       3 people
sebastien_family_facilities.csv   6 facilities
sebastien_family_encounters.csv   49 encounters
sebastien_family_tasks.csv        23 tasks
README_sebastien_family_dataset.txt   this file

======================================================================
PEOPLE (exactly three; no others exist)
======================================================================
person-001  Maya Sebastien   DOB 1981-03-12  age 45  account holder
person-002  Grace Sebastien  DOB 1946-11-02  age 80  care recipient
            born St. Thomas, U.S. Virgin Islands
person-003  Leo Sebastien    DOB 2018-05-09  age 8   dependent child
Ages are as of 2026-12-05.

Relationships asserted: Maya is Grace's granddaughter (supplied) and
Leo's verified legal guardian (from the guardian verification record).
Not asserted: any Leo to Grace relationship, any parentage beyond
guardianship, any other relative. Leo's sex was not supplied, so
Patient.gender = "unknown" and no growth percentiles are computed.

======================================================================
ORGANIZATIONS (six)
======================================================================
facility-001 Oakwood Family Practice      primary care
facility-002 Riverside General Hospital   hospital and urgent care
facility-003 Heart & Vascular Center      cardiology
facility-004 Willow Pediatrics            pediatric care
facility-005 Massac Nursing Home          nursing home
facility-006 Salterra at Dunedin          care facility (type not supplied)
No addresses, ownership, affiliations, or any relationship between
Massac Nursing Home and Salterra at Dunedin are asserted.

======================================================================
TIME MODEL
======================================================================
Dataset window: 2020-12-05 to 2026-12-05.
Dense 12 month history: 2025-12-05 to 2026-12-05 (daily wearable and
nutrition data, all workflows, the fall scenario, most encounters).
Earlier years hold sparse anchor records only: Maya's 2021 headache
evaluation and annual visits, Grace's Massac residency (2021-03 to
2025-06) and transition to Salterra, Leo's annual wellness visits and
in window immunizations. Forward dates appear only as task due dates
and consent expiry dates. Timestamps are UTC.

======================================================================
SCENARIO HIGHLIGHTS (all fictional)
======================================================================
Maya: migraine without aura since 2021. After a 2026-05-12 visit she
  adopts a sleep and hydration plan. Monthly averages move from
  6.5 h sleep, 1658.2 mL water, 6 headache days
  (2026-01) to 7.1 h, 2270.7 mL, 3 headache days (2026-11).
  Steps rise and resting heart rate falls over the year. Headache
  days are more likely after short sleep and low water days, so an
  agent can find the correlation. Energy always equals 4P+4C+9F.

Grace: hypertension, atrial fibrillation, knee osteoarthritis, and
  Alzheimer's disease, mild stage. Memory concerns and a mild
  cognitive disorder were noted at Massac in 2022 (screening score
  25 of 30). Alzheimer's disease was documented on 2024-09-17 (score
  21), and donepezil was started 2024-10-15. The score was 19 in March
  2026. Her care plan uses dementia supports: a consistent routine,
  written schedules, staff medication administration, and quarterly
  screening. The diagnosis is explicitly NOT an incapacity
  determination; Grace signs her own consents and leads an advance
  care planning conversation requested for December 2026. Lived at
  Massac Nursing Home 2021 to 2025, then Salterra at Dunedin. On 2026-10-14 she has a fictional fall, is
  seen in Riverside's ED, stays overnight for observation and returns
  to Salterra on 2026-10-16. Follow up: discharge summary shared with
  Salterra, safety review, primary care visit, cardiology review,
  historical medication record from Massac, and a medication
  reconciliation that found a discrepancy (meclizine on the facility
  list, not on the discharge list). The app flagged it and changed
  nothing. The ED found no delirium and cognition at her baseline. The safety
  review added night lighting and orientation aids. Open gaps:
  reconciliation overdue, PT evaluation not arranged (proposed call
  awaiting Maya's approval), consent renewal, advance care planning.

Leo: wellness visits every November 2021 to 2026, growth measured
  each time (pounds and inches), urgent care for a wrist sprain on
  2026-03-21 with a recheck on 2026-04-02, immunization review after
  the 2026-11-17 visit. Open gaps: 2026-27 influenza vaccine not
  documented, school certificate pending.

======================================================================
ACCESS, CONSENT AND AUTHORITY MODEL
======================================================================
Four separate concepts, stored separately:
  account ownership   household admin only, no record access
  patient consent     FHIR Consent signed by the patient or guardian
  delegated access    scoped, time limited, revocable grants
  legal authority     verified documents only; never inferred
Grace: Maya's first request (2026-01-10) was DENIED. Grace was then
  identity proofed and signed her own scoped delegation (2026-01-20
  to 2027-01-20). There is no power of attorney or guardianship on file.
  Age, residence and the Alzheimer's diagnosis are never used to
  infer incapacity.
  The consent has an explicit deny provision for disclosure to Leo.
Leo: proxy access was denied until guardian verification succeeded
  (2025-12-08); then the guardian proxy consent was activated.
Revocation: supported for all grants; Grace alone can revoke hers.

======================================================================
TEFCA MODEL (technical assumptions)
======================================================================
TEFCA is modeled as a network and governance framework, not a
universal FHIR API. Flow: IAL2 identity proofing and MFA, then an
Individual Access Services request through an IAS Provider connected
to a QHIN, then patient discovery, then document query and retrieve
(mostly C-CDA). Next come storage of source documents, normalization
into the app's FHIR R4 store, Provenance, consent based sharing, and
authorization enforcement. Each TEFCA query is the individual's OWN
request; family access happens only inside the app through grants.
Assumptions to confirm: the QHIN and exchange profile versions are
placeholders. Guardian retrieval for a minor under IAS depends on
current TEFCA SOPs, so Leo's records are modeled as arriving through
guardian authorized connections.

======================================================================
VOICEAI GUARDRAILS DEMONSTRATED
======================================================================
vc-001 Oakwood: authorized, approved, confirmed by the practice.
vc-002 Heart & Vascular: voicemail, no PHI left, NOT marked complete
       until the clinic called back.
vc-003 Massac: facility required written authorization; records
       arrived later.
vc-004 PT: proposed but not placed, awaiting explicit approval.
vc-005 Unverified inbound caller: nothing disclosed.

======================================================================
FHIR RESOURCE COUNTS
======================================================================
  AuditEvent          46
  CarePlan            4
  Condition           9
  Consent             7
  Device              6
  DocumentReference   15
  Encounter           49
  Immunization        8
  MedicationRequest   5
  MedicationStatement 8
  Observation         851
  Organization        6
  Patient             3
  Provenance          14
  RelatedPerson       2
  Task                23
  TOTAL               1056

Observation patterns: daily wearable summary (4 components), daily
nutrition summary (5 components), headache diary entries, monthly
summaries, clinic vitals, growth, and assessment scores. Codes: LOINC
and SNOMED CT where well established; app CodeSystem
https://demo.sebastien-family.example/CodeSystem/companion-codes for
consumer metrics and synthetic assessment scores. Medications are
text only (no RxNorm codes) and have no named prescribers.

======================================================================
VALIDATION PERFORMED
======================================================================
64 automated checks passed, including: unique IDs, zero dangling
references (FHIR and app JSON), three people with exact names, DOBs
and ages, Grace's birthplace, six organizations, no invented
addresses, every encounter, observation, task and other clinical
resource linked to an existing patient and facility, all dates
inside the window, ordered timelines, monotonic growth with matching
BMI, nutrition energy consistency, synthetic labels on every
resource, consent before delegate access, guardian verification
before proxy access, approval before every VoiceAI call, an active Alzheimer's diagnosis with
declining screening scores and consistent medications, and CSV to
FHIR agreement. The whole bundle also parsed against the FHIR R4
Pydantic models (fhir.resources 6.5.0) with no errors. That check
confirms structure, not full profile conformance; run the HL7 FHIR
Validator if you need US Core conformance.

======================================================================
HOW TO USE
======================================================================
Load into a FHIR server: POST the bundle's resources as a transaction
  (change Bundle.type to "transaction" and add request.method PUT,
  request.url ResourceType/id to each entry), or load them one by one.
Python:  b = json.load(open("sebastien_family_fhir_r4_bundle.json"))
         by_type = collections.Counter(e["resource"]["resourceType"] for e in b["entry"])
Filter synthetic data: meta.security code HTEST.
Dashboard: start from application.json household.members, apply
  access_management.access_grants for the signed in user, then pull
  FHIR resources by Patient reference.
Agent demo: see agentic_ai.demo_prompts and open_care_gaps_as_of_2026_12_05.
