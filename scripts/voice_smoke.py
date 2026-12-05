"""Operator-attended live voice smoke test. Places one real phone call only after typed confirmation.

    uv run --locked --env-file .env python -m scripts.voice_smoke --dry-run
    uv run --locked --env-file .env python -m scripts.voice_smoke
    uv run --locked --env-file .env python -m scripts.voice_smoke --resume <conversation_id>
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

from app.voice import (CallLedger, CallStarted, VoiceClient, VoiceConfig, VoiceError, demo_call_key, demo_request,
                       evaluate, place_call)

LEDGER = Path(".runtime") / "voice_calls.json"


def describe(request, config):
    print("FICTIONAL DEMONSTRATION — real outbound phone call, fictional appointment.")
    print(f"  Patient:   {request.patient_name} (fictional)")
    print(f"  Provider:  {request.provider_name} (fictional)")
    print(f"  Reason:    {request.appointment_reason}")
    print(f"  Window:    {request.preferred_window}, {request.earliest_date} to {request.latest_date}, "
          f"{request.earliest_time:%H:%M}-{request.latest_time:%H:%M} {request.timezone}")
    print(f"  Caregiver: {request.caregiver_name}")
    print(f"  Calling:   {config.masked_number} (DEMO_CLINIC_PHONE_NUMBER, the consenting mock receptionist)")


def report(outcome):
    print()
    if outcome.status == "confirmed":
        stamp = outcome.appointment_at
        print("Appointment confirmed:")
        print(f"Patient: {outcome.patient_name}")
        print(f"Provider: {outcome.provider_name}")
        print(f"Date: {outcome.appointment_date}")
        print(f"Time: {outcome.appointment_time:%H:%M} {stamp.tzname()}")
        if outcome.confirmation_reference:
            print(f"Reference: {outcome.confirmation_reference}")
        print("Evidence:\n  " + outcome.evidence_excerpt.replace("\n", "\n  "))
    else:
        label = {"not_confirmed": "Appointment NOT confirmed", "review_required": "Needs human review",
                 "call_failed": "Call did not complete"}[outcome.status]
        print(f"{label}: {', '.join(outcome.reasons) or 'no reason given'}")
        collected = {k: v for k, v in outcome.data_collection.items() if v not in (None, "")}
        if collected:
            print("Collected data (unverified): " + json.dumps(collected))
    if outcome.transcript_summary:
        print(f"Summary: {outcome.transcript_summary}")
    print(f"\nSource: ElevenLabs conversation {outcome.conversation_id}" + (f" (call {outcome.call_sid})" if outcome.call_sid else ""))
    print("Appointment arrangement only. No medical care has been provided.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="Validate configuration and print the request; no call")
    parser.add_argument("--resume", metavar="CONVERSATION_ID", help="Poll an existing conversation instead of dialing")
    parser.add_argument("--output", type=Path, help="Write the structured outcome as JSON")
    parser.add_argument("--timeout", type=int, default=600, help="Seconds to wait for completion and analysis")
    parser.add_argument("--transcript", action="store_true", help="Print the full transcript")
    args = parser.parse_args(argv)

    config = VoiceConfig.from_env()
    request = demo_request()
    client = VoiceClient(config)
    key, entry = None, {}
    if args.resume:
        entries = json.loads(LEDGER.read_text()) if LEDGER.exists() else {}
        key, entry = next(((k, v) for k, v in entries.items() if v.get("conversation_id") == args.resume), (None, {}))
        if entry.get("request_date"):
            request = demo_request(date.fromisoformat(entry["request_date"]))
        else:
            print("No ledger entry for this conversation; validating against today's scheduling window.")
    try:
        # Resuming only reads an existing conversation, so it works with dialing disabled.
        config.check(live=not (args.dry_run or args.resume))
        describe(request, config)
        if args.dry_run:
            payload = client.outbound_payload(request)
            payload["to_number"] = config.masked_number
            print("\nDry run. Request that would be sent (API key omitted):")
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0
        ledger = CallLedger(LEDGER)
        if args.resume:
            started = CallStarted(conversation_id=args.resume, call_sid=entry.get("call_sid"))
        else:
            print("\nThis will place a REAL phone call to the configured mock receptionist.")
            if input("Type CALL to dial, anything else to cancel: ").strip() != "CALL":
                print("Cancelled. No call placed.")
                return 1
            key = demo_call_key(request)
            if ledger.get(key):
                print(f"A call for {key} was already initiated ({ledger.get(key)}).")
                print(f"Resume it with --resume, or delete {LEDGER} to deliberately place another call.")
                return 1
            started = place_call(client, ledger, key, request)
            print("Call initiated.")
            print(f"Conversation ID: {started.conversation_id}" + (f"  Call SID: {started.call_sid}" if started.call_sid else ""))
        print("Waiting for conversation completion...")
        messages = {"initiated": "Dialing...", "in-progress": "Call in progress...", "analyzing": "Analyzing conversation...",
                    "done": "Analysis complete.", "failed": "Call failed."}
        conversation = client.wait_for_result(started.conversation_id, timeout=args.timeout,
                                              on_status=lambda s: print(messages.get(s, f"Status: {s}")))
        outcome = evaluate(conversation, request, started, config.agent_id)
        if key:
            ledger.update(key, state=outcome.status)
        report(outcome)
        if args.transcript:
            print("\nTranscript:")
            for turn in outcome.transcript:
                print(f"  {'STAR' if turn.role == 'agent' else 'Receptionist'}: {turn.message}")
        if args.output:
            args.output.write_text(outcome.model_dump_json(indent=2))
            print(f"Saved {args.output}")
        return 0 if outcome.status == "confirmed" else 3
    except VoiceError as exc:
        print(f"\n{exc.code}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
