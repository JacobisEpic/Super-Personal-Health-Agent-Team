"""Deterministic cross-source pattern check. No model judgment: fixed cues, a personal baseline and a fixed threshold."""
from datetime import datetime, timedelta
from statistics import median

from .store import now, rows

CONFUSION = ("confus", "disorient", "reorient")
APPETITE = ("appetite", "ate less", "ate about a quarter", "ate very little", "declined her", "declined dinner", "skipped")
RECENT = timedelta(hours=48)
HISTORY = timedelta(days=14)
RISE_BPM = 10
MIN_BASELINE = 5

INSIGHT = ("Recent caregiver observations and elevated resting heart rate indicate a change from the patient's baseline. "
           "These combined signals may suggest an emerging infection. Clinical evaluation is recommended.")
FRAMING = "A potential health concern for a clinician to evaluate. STAR does not diagnose."
SAFETY = "If she has trouble breathing, chest pain, a fall, or is hard to wake, call 911."


def text(source):
    return source["payload"]["text"]


def evidence(source, role, label, finding, alone, **extra):
    return {"role": role, "label": label, "finding": finding, "alone": alone, "source_id": source["id"],
            "source_name": source["source_name"], "source_type": source["source_type"],
            "occurred_at": source["occurred_at"], "excerpt": text(source), **extra}


def combined_signals(db, pid):
    """Return the cross-source alert for pid when every signal is present, else an empty list."""
    clock = datetime.fromisoformat(now(db))
    recent, history = (clock - RECENT).isoformat(), (clock - HISTORY).isoformat()
    window = rows(db, """SELECT * FROM sources WHERE profile_id=? AND occurred_at>? AND occurred_at<=?
                         ORDER BY occurred_at,rowid""", (pid, history, clock.isoformat()))
    reports = [s for s in window if s["source_type"] == "care_team" and s["occurred_at"] > recent]
    confusion = next((s for s in reports if any(c in text(s).lower() for c in CONFUSION)), None)
    appetite = next((s for s in reports if any(c in text(s).lower() for c in APPETITE)), None)
    heart = [s for s in window if s["source_type"] == "wearable"
             and s["payload"].get("observation_type") == "resting_heart_rate"]
    before = [s["payload"]["value"] for s in heart if s["occurred_at"] <= recent]
    latest = next((s for s in reversed(heart) if s["occurred_at"] > recent), None)
    diagnosis = next((s for s in rows(db, """SELECT * FROM sources WHERE profile_id=? AND source_type='ehr'
                                           AND occurred_at<=? ORDER BY occurred_at DESC""", (pid, clock.isoformat()))
                      if "alzheimer" in text(s).lower()), None)
    if not (confusion and appetite and latest and diagnosis and len(before) >= MIN_BASELINE):
        return []
    baseline = round(median(before))
    if latest["payload"]["value"] - baseline < RISE_BPM:
        return []
    bpm = round(latest["payload"]["value"])
    series = [{"at": s["occurred_at"], "value": s["payload"]["value"], "recent": s["occurred_at"] > recent} for s in heart]
    signals = [
        evidence(confusion, "morning_caregiver", "Morning caregiver", "More confused than usual",
                 "Saw one confused morning. Without the evening shift or the heart rate, that reads as a harder day with dementia."),
        evidence(appetite, "evening_caregiver", "Evening caregiver", "Ate much less than usual",
                 "Saw one small dinner. A different caregiver on a different shift, with no view of the morning."),
        evidence(latest, "wearable", "Wrist wearable", f"Resting heart rate {bpm} bpm, baseline {baseline} bpm",
                 "Neither caregiver checks the wearable trend. A single reading is still within a normal adult range.",
                 baseline=baseline, value=bpm, rise=bpm - baseline, series=series),
        evidence(diagnosis, "records", "Medical records", "Established Alzheimer's disease",
                 "Explains why confusion alone is easy to attribute to the diagnosis rather than a new change."),
    ]
    return [{"id": f"sig_{pid}_baseline_change", "kind": "combined_signal", "severity": "attention",
             "title": "Possible change from baseline", "summary": INSIGHT, "framing": FRAMING, "safety": SAFETY,
             "detected_at": clock.isoformat(), "window_hours": int(RECENT.total_seconds() // 3600),
             "rule": f"Confusion and reduced appetite reported by caregivers within {int(RECENT.total_seconds() // 3600)} hours, "
                     f"and resting heart rate at least {RISE_BPM} bpm above the {len(before)}-day personal baseline, "
                     "in a person with a documented cognitive diagnosis.",
             "action": {"label": "Ask STAR to arrange a clinical evaluation",
                        "prompt": "Can you help arrange a clinical evaluation for Grace with Dr. Rivera soon?"},
             "signals": signals}]
