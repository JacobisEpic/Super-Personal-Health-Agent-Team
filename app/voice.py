"""Outbound voice appointment adapter for the fictional STAR demo.

Places one ElevenLabs native-Twilio outbound call to a server-configured, consenting demo participant, polls the
conversation until post-call analysis exists, and validates the agent's data collection into a typed outcome.
It writes no care-task state; callers decide what a validated outcome means.
"""
import fcntl
import json
import os
import re
import socket
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from http.client import HTTPException as HTTPTransportError
from pathlib import Path
from time import monotonic, sleep
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

API_BASE = "https://api.elevenlabs.io"
OUTBOUND_PATH = "/v1/convai/twilio/outbound-call"
CONVERSATION_PATH = "/v1/convai/conversations/{}"
DYNAMIC_VARIABLES = ("patient_name", "provider_name", "appointment_reason", "preferred_window",
                     "caregiver_name", "current_date", "timezone", "scheduling_preferences", "scheduling_constraints",
                     "calendar_conflicts", "follow_up_deadline")
# A confirmed time that breaks only these was explicitly booked but is outside what was authorized.
CONSTRAINT_REASONS = {"date_outside_authorized_range", "weekend_not_authorized", "time_outside_authorized_window",
                      "calendar_conflict"}
E164 = re.compile(r"^\+[1-9]\d{7,14}$")
ZONE_ALIASES = {"est": "America/New_York", "edt": "America/New_York", "et": "America/New_York", "eastern": "America/New_York",
                "cst": "America/Chicago", "cdt": "America/Chicago", "ct": "America/Chicago", "central": "America/Chicago",
                "mst": "America/Denver", "mdt": "America/Denver", "mt": "America/Denver", "mountain": "America/Denver",
                "pst": "America/Los_Angeles", "pdt": "America/Los_Angeles", "pt": "America/Los_Angeles",
                "pacific": "America/Los_Angeles"}
CONFIRMS = re.compile(r"\b(confirm(ed|ing)?|booked|scheduled|all set|you're set|you are set|got (you|him|her|them) down|"
                      r"put (you|him|her|them) down|see (you|him|her|them)|reserved)\b", re.I)
NEGATES = re.compile(r"\b(not|no|can't|cannot|couldn't|unable|won't|unfortunately)\b|n't\b", re.I)
# A plain "yes" confirms only as the reply to an agent question that asks to confirm a specific day and time.
# "Can I book Friday at 9?" followed by "Yes" is agreement to proceed, not yet a confirmed booking.
AFFIRMS = re.compile(r"^\W*((uh|um|oh|ah)\W+)?(yes|yeah|yep|yup|correct|that's right|that is right|right|sure|absolutely|"
                     r"certainly|it is|ok|okay)\b", re.I)
ASKS_TO_CONFIRM = re.compile(r"\bconfirm(ed|ing)?\b", re.I)
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
NAMES_DAY = re.compile(r"\b(" + "|".join(WEEKDAYS) + r"|january|february|march|april|may|june|july|august|september|october|"
                       r"november|december|\d{1,2}(st|nd|rd|th))\b", re.I)
NAMES_TIME = re.compile(r"\b\d{1,2}(:\d{2})?\s*[ap]\.?\s?m\b|\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
                        r"(\s+(thirty|fifteen|forty[- ]five))?\s+(o'clock|[ap]\.?\s?m\b)|\bnoon\b", re.I)
# A future-tense "confirm" in the same sentence ("I'll follow up with Dr. Morgan to confirm") is a promise, not a booking.
DEFERS = re.compile(r"\b(call (you |him |her |them )?back|get back to (you|him|her|them)|let (you|him|her|them) know|"
                    r"tentative(ly)?|pencil(ed|led)? (you|him|her|them) in)\b|"
                    r"(\b(will|going to|need to|have to|must)\b|'ll\b)(\b(dr|mr|mrs|ms)\.|[^.?!])*\bconfirm\b", re.I)


class VoiceError(Exception):
    code = "voice_error"


class VoiceDisabled(VoiceError):
    code = "disabled"


class VoiceConfigError(VoiceError):
    code = "missing_configuration"


class VoiceAuthError(VoiceError):
    code = "authentication_failed"


class VoiceProviderError(VoiceError):
    code = "provider_error"


class VoiceAmbiguous(VoiceError):
    """The request may have reached ElevenLabs. A call could be ringing; never retry automatically."""
    code = "ambiguous_initiation"


class VoiceDuplicate(VoiceError):
    code = "duplicate_call"


class VoicePollTimeout(VoiceError):
    code = "poll_timeout"


@dataclass(frozen=True)
class VoiceConfig:
    enabled: bool
    api_key: str
    agent_id: str
    phone_number_id: str
    to_number: str
    base_url: str = API_BASE

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        return cls(enabled=(env.get("VOICE_CALL_ENABLED") or "false").strip().lower() == "true",
                   api_key=(env.get("ELEVENLABS_API_KEY") or "").strip(),
                   agent_id=(env.get("ELEVENLABS_AGENT_ID") or "").strip(),
                   phone_number_id=(env.get("ELEVENLABS_PHONE_NUMBER_ID") or "").strip(),
                   to_number=(env.get("DEMO_CLINIC_PHONE_NUMBER") or "").strip())

    def missing(self):
        names = {"ELEVENLABS_API_KEY": self.api_key, "ELEVENLABS_AGENT_ID": self.agent_id,
                 "ELEVENLABS_PHONE_NUMBER_ID": self.phone_number_id, "DEMO_CLINIC_PHONE_NUMBER": self.to_number}
        return [k for k, v in names.items() if not v]

    def check(self, live=True):
        """Raise unless the configuration can place a call. Dry runs pass live=False and skip the enable flag."""
        if self.missing():
            raise VoiceConfigError("Missing " + ", ".join(self.missing()))
        if not E164.match(self.to_number):
            raise VoiceConfigError("DEMO_CLINIC_PHONE_NUMBER must be E.164, for example +15551234567")
        if live and not self.enabled:
            raise VoiceDisabled("Set VOICE_CALL_ENABLED=true to place a real call")

    @property
    def masked_number(self):
        return mask(self.to_number)


def mask(number):
    return (number[:2] + "•" * max(len(number) - 6, 0) + number[-4:]) if len(number) > 6 else "•" * len(number)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)


class AppointmentRequest(Strict):
    """Fictional request plus the scheduling constraints the patient authorized. There is no destination field."""
    patient_name: str = Field(min_length=1, max_length=80)
    provider_name: str = Field(min_length=1, max_length=80)
    appointment_reason: str = Field(min_length=1, max_length=200)
    preferred_window: str = Field(min_length=1, max_length=200)
    caregiver_name: str = Field(min_length=1, max_length=80)
    timezone: str = "America/New_York"
    current_date: date
    earliest_date: date
    latest_date: date
    weekdays_only: bool = True
    earliest_time: time = time(8, 0)
    latest_time: time = time(12, 0)
    # Context the agent negotiates with. `busy` is also checked by the backend against whatever the call returns.
    busy: tuple[tuple[AwareDatetime, AwareDatetime], ...] = ()
    calendar_conflicts: str = Field(default="None on file", max_length=600)
    remembered_preferences: str = Field(default="None on file", max_length=400)
    scheduling_constraints: str = Field(default="", max_length=400)
    follow_up_deadline: date | None = None  # The clinician's deadline when it differs from the last authorized date.

    @model_validator(mode="after")
    def check_window(self):
        ZoneInfo(self.timezone)
        if not self.current_date <= self.earliest_date <= self.latest_date:
            raise ValueError("Require current_date <= earliest_date <= latest_date")
        if self.earliest_time >= self.latest_time:
            raise ValueError("earliest_time must precede latest_time")
        return self

    def dynamic_variables(self):
        d, due = self.current_date, self.follow_up_deadline or self.latest_date
        return {"patient_name": self.patient_name, "provider_name": self.provider_name,
                "appointment_reason": self.appointment_reason, "preferred_window": self.preferred_window,
                "caregiver_name": self.caregiver_name, "current_date": f"{d:%B} {d.day}, {d.year}", "timezone": self.timezone,
                "scheduling_preferences": self.remembered_preferences,
                "scheduling_constraints": self.scheduling_constraints or
                f"{self.preferred_window}, {self.earliest_date:%B} {self.earliest_date.day} through {self.latest_date:%B} "
                f"{self.latest_date.day}, between {self.earliest_time:%I:%M %p} and {self.latest_time:%I:%M %p}",
                "calendar_conflicts": self.calendar_conflicts,
                "follow_up_deadline": f"{due:%A}, {due:%B} {due.day}, {due.year}"}

    def violations(self, when):
        """Why a confirmed time is outside what was authorized; empty when it is inside."""
        local = when.astimezone(ZoneInfo(self.timezone))
        return ([] if self.earliest_date <= local.date() <= self.latest_date else ["date_outside_authorized_range"]) + \
            (["weekend_not_authorized"] if self.weekdays_only and local.weekday() >= 5 else []) + \
            ([] if self.earliest_time <= local.time() <= self.latest_time else ["time_outside_authorized_window"]) + \
            (["calendar_conflict"] if any(start <= when < end for start, end in self.busy) else [])


def demo_request(today=None):
    """The fixed fictional scenario used by the smoke test and demo page."""
    zone = "America/New_York"
    today = today or datetime.now(ZoneInfo(zone)).date()
    return AppointmentRequest(patient_name="Grace Sebastien", provider_name="Dr. Morgan",
                              appointment_reason="Routine clinician-requested follow-up", preferred_window="Weekday mornings",
                              caregiver_name="Maya Sebastien", timezone=zone, current_date=today,
                              earliest_date=today + timedelta(days=1), latest_date=today + timedelta(days=14))


def demo_call_key(request):
    """One ledger key per scenario day, shared by the smoke test and demo page so neither can redial the other's call."""
    return f"demo:{request.patient_name}:{request.current_date}"


class CallStarted(Strict):
    conversation_id: str
    call_sid: str | None = None
    message: str = ""


class TranscriptTurn(Strict):
    role: str
    message: str
    time_in_call_secs: float | None = None


class AppointmentOutcome(Strict):
    status: Literal["confirmed", "not_confirmed", "review_required", "call_failed"]
    conversation_id: str
    call_sid: str | None = None
    patient_name: str
    provider_name: str
    appointment_date: date | None = None
    appointment_time: time | None = None
    appointment_timezone: str | None = None
    confirmation_reference: str | None = None
    reasons: list[str] = Field(default_factory=list)
    evidence_excerpt: str | None = None
    conversation_status: str
    call_successful: str | None = None
    call_result: str | None = None
    termination_reason: str | None = None
    transcript_summary: str | None = None
    transcript: list[TranscriptTurn] = Field(default_factory=list)
    data_collection: dict = Field(default_factory=dict)
    call_started_unix: float | None = None
    call_duration_secs: float | None = None

    @property
    def offered_at(self):
        """The time the call returned, whether or not it was accepted as a confirmation."""
        if not (self.appointment_date and self.appointment_time and self.appointment_timezone):
            return None
        return datetime.combine(self.appointment_date, self.appointment_time, ZoneInfo(self.appointment_timezone))

    @property
    def appointment_at(self):
        return self.offered_at if self.status == "confirmed" else None


def urllib_transport(method, url, headers, body, timeout):
    """Return (status, parsed JSON or None). Raises URLError/timeout for transport failures."""
    data = json.dumps(body).encode() if body is not None else None
    request = Request(url, data=data, method=method, headers={**headers, "Accept": "application/json",
                                                               **({"Content-Type": "application/json"} if data else {})})
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read()
            status = response.status
    except HTTPError as exc:
        raw, status = exc.read(), exc.code
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, None


def _not_sent(exc):
    """True only when the connection demonstrably failed before the request could be delivered."""
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, (ConnectionRefusedError, socket.gaierror))


def _detail(payload):
    if isinstance(payload, dict):
        detail = payload.get("detail", payload.get("message"))
        if isinstance(detail, dict):
            return str(detail.get("message") or detail.get("status") or detail)[:300]
        if detail:
            return str(detail)[:300]
    return ""


class VoiceClient:
    def __init__(self, config, transport=urllib_transport, timeout=20):
        self.config, self.transport, self.timeout = config, transport, timeout

    def _headers(self):
        return {"xi-api-key": self.config.api_key}

    def outbound_payload(self, request):
        return {"agent_id": self.config.agent_id, "agent_phone_number_id": self.config.phone_number_id,
                "to_number": self.config.to_number,
                "conversation_initiation_client_data": {"dynamic_variables": request.dynamic_variables()}}

    def start_call(self, request):
        """Place exactly one outbound call. Never retried: ambiguity raises VoiceAmbiguous."""
        self.config.check(live=True)
        try:
            status, body = self.transport("POST", self.config.base_url + OUTBOUND_PATH, self._headers(),
                                          self.outbound_payload(request), self.timeout)
        except (TimeoutError, socket.timeout) as exc:
            raise VoiceAmbiguous("Call initiation timed out; a call may have started. Check ElevenLabs before retrying.") from exc
        except (URLError, OSError, HTTPTransportError) as exc:
            if _not_sent(exc):
                raise VoiceProviderError(f"Could not reach ElevenLabs ({type(exc).__name__}); no call was placed") from exc
            raise VoiceAmbiguous("Connection failed mid-request; a call may have started. Check ElevenLabs before retrying.") from exc
        if status in (401, 403):
            raise VoiceAuthError(f"ElevenLabs rejected the credentials (HTTP {status}). {_detail(body)}".strip())
        if status >= 500:
            raise VoiceAmbiguous(f"ElevenLabs returned HTTP {status}; a call may have started. Check before retrying.")
        if status == 200 and not isinstance(body, dict):
            raise VoiceAmbiguous("ElevenLabs accepted the request but the response was unreadable; check before retrying.")
        if status != 200:
            raise VoiceProviderError(f"ElevenLabs returned HTTP {status}. {_detail(body)}".strip())
        if body.get("success") is not False and body.get("success") is not True:
            raise VoiceAmbiguous("ElevenLabs accepted the request without saying whether the call started; check before retrying.")
        if body.get("success") is not True:
            raise VoiceProviderError("ElevenLabs did not start the call: " + (str(body.get("message") or "no reason given"))[:300])
        conversation_id = body.get("conversation_id")
        if not isinstance(conversation_id, str) or not conversation_id.strip():
            raise VoiceAmbiguous("ElevenLabs reported success without a conversation ID; check the dashboard before retrying.")
        call_sid = body.get("callSid")
        return CallStarted(conversation_id=conversation_id, call_sid=call_sid if isinstance(call_sid, str) else None,
                           message=str(body.get("message") or ""))

    def get_conversation(self, conversation_id):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", conversation_id or ""):
            raise VoiceProviderError("Invalid conversation ID")
        try:
            status, body = self.transport("GET", self.config.base_url + CONVERSATION_PATH.format(conversation_id),
                                          self._headers(), None, self.timeout)
        except (URLError, OSError, HTTPTransportError) as exc:
            raise VoiceProviderError(f"Conversation lookup failed ({type(exc).__name__})") from exc
        if status in (401, 403):
            raise VoiceAuthError(f"ElevenLabs rejected the credentials (HTTP {status})")
        if status != 200 or not isinstance(body, dict):
            raise VoiceProviderError(f"Conversation lookup returned HTTP {status}. {_detail(body)}".strip())
        if body.get("conversation_id") not in (None, conversation_id):
            raise VoiceProviderError("Conversation lookup returned a different conversation")
        return body

    def wait_for_result(self, conversation_id, timeout=600, interval=3, on_status=None, clock=monotonic, pause=sleep):
        """Poll until the call failed, or ended with post-call analysis available. Transient lookup errors are retried."""
        deadline, last, errors = clock() + timeout, None, 0
        while True:
            try:
                conversation = self.get_conversation(conversation_id)
                errors = 0
            except VoiceAuthError:
                raise
            except VoiceProviderError:
                errors += 1
                if errors >= 5:
                    raise
                conversation = None
            if conversation is not None:
                status = conversation.get("status")
                ready = status == "failed" or (status == "done" and analysis_ready(conversation))
                phase = "analyzing" if status in ("done", "processing") and not ready else status
                if on_status and phase != last:
                    on_status(phase)
                last = phase
                if ready:
                    return conversation
            if clock() + interval > deadline:
                raise VoicePollTimeout(f"No completed analysis after {timeout}s (last status: {last or 'unknown'})")
            pause(interval)


def analysis_ready(conversation):
    analysis = conversation.get("analysis")
    return isinstance(analysis, dict) and isinstance(analysis.get("data_collection_results"), dict) \
        and bool(analysis["data_collection_results"])


def collected(analysis):
    """Flatten data_collection_results {id: {value, rationale}} to {id: value}, in this adapter's field names.

    The live STAR agent collects `scheduling_status`, `confirmed_date`, `confirmed_time`, `confirmed_provider` and
    `clinic_notes`; those are mapped onto the names `evaluate` reads. It collects no timezone or reference."""
    results = (analysis or {}).get("data_collection_results") or {}
    data = {k: (v.get("value") if isinstance(v, dict) else None) for k, v in results.items()}
    if "scheduling_status" in data and "appointment_confirmed" not in data:
        status = (_text(data["scheduling_status"]) or "").lower()
        data.update(appointment_confirmed=(status == "scheduled") if status else None,
                    appointment_date=data.get("confirmed_date"), appointment_time=data.get("confirmed_time"),
                    provider_name=data.get("confirmed_provider"),
                    failure_reason=status if status and status != "scheduled" else None)
    return data


MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september",
                                      "october", "november", "december"), 1)}


def _day(value, request, years=()):
    """A collected date. `years` are the years said on the call. A collected date without a year takes the one year
    that was said; with none said, the analysis model's year is its own assumption, so a date outside the authorized
    range is read as the next occurrence of that month and day. Several different spoken years are not guessed."""
    years = set(years)
    year_spoken = bool(years)
    text = _text(value)
    if not text:
        return None
    try:
        day = date.fromisoformat(text)
    except ValueError:
        found = re.search(r"([A-Za-z]+)\.? (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))?", text)
        month = found and next((n for m, n in MONTHS.items() if m.startswith(found[1].lower()) and len(found[1]) >= 3), None)
        if not month:
            return None
        if not found[3] and len(years) > 1:
            return None
        year_spoken = bool(found[3] or years)
        try:
            day = date(int(found[3] or next(iter(years), request.current_date.year)), month, int(found[2]))
        except ValueError:
            return None
    if not year_spoken and not request.earliest_date <= day <= request.latest_date:
        for year in (request.current_date.year, request.current_date.year + 1):
            try:
                moved = day.replace(year=year)
            except ValueError:
                continue
            if moved >= request.current_date:
                return moved
    return day


def _clock(value):
    """24-hour HH:MM, or a 12-hour time such as "9:00 AM" or "9 a.m."."""
    text = (_text(value) or "").lower().replace(".", "")
    found = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*(am|pm|a m|p m)?", text)
    if not found or not (found[2] or found[3]):
        return None
    hour, minute = int(found[1]), int(found[2] or 0)
    if found[3]:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if found[3].startswith("p") else 0)
    return time(hour, minute) if hour < 24 and minute < 60 else None


def _text(value):
    if value is None:
        return None
    text = str(value).strip()
    return text if text and text.lower() not in {"null", "none", "n/a", "unknown"} else None


def _number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _flag(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
        return value.strip().lower() == "true"
    return None


def _zone(value):
    text = _text(value)
    if not text:
        return None
    name = ZONE_ALIASES.get(text.lower().replace(" time", "").strip(), text)
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return name


def _same_name(a, b):
    """Same person, allowing a surname alone ("Dr. Rivera" for "Dr. Elena Rivera")."""
    def norm(s):
        return re.findall(r"[a-z]+", re.sub(r"\b(dr|doctor)\b\.?", "", (s or "").lower()))
    a, b = norm(a), norm(b)
    return bool(a and b) and a[-1] == b[-1] and (set(a) <= set(b) or set(b) <= set(a))


def transcript_turns(conversation):
    turns = []
    for turn in conversation.get("transcript") or []:
        if isinstance(turn, dict) and _text(turn.get("message")):
            turns.append(TranscriptTurn(role=str(turn.get("role")), message=turn["message"].strip(),
                                        time_in_call_secs=turn.get("time_in_call_secs")))
    return turns


def asks_to_confirm_a_specific_time(turn):
    return bool(turn and turn.role == "agent" and "?" in turn.message and ASKS_TO_CONFIRM.search(turn.message)
                and NAMES_DAY.search(turn.message) and NAMES_TIME.search(turn.message))


def confirmation_excerpt(turns):
    """The receptionist (ElevenLabs role 'user') must explicitly confirm: in their own words, or with a plain yes to the
    agent's immediately preceding question asking to confirm a specific day and time. Returns the exchange."""
    for i in range(len(turns) - 1, -1, -1):
        turn = turns[i]
        if turn.role != "user" or NEGATES.search(turn.message) or DEFERS.search(turn.message):
            continue
        if CONFIRMS.search(turn.message) or (AFFIRMS.search(turn.message) and i and asks_to_confirm_a_specific_time(turns[i - 1])):
            prior = next((t for t in reversed(turns[:i]) if t.role == "agent"), None)
            lines = ([f"STAR: {prior.message}"] if prior else []) + [f"Receptionist: {turn.message}"]
            return "\n".join(lines)[:600]
    return None


def evaluate(conversation, request, started, agent_id=None):
    """Turn a polled conversation into a validated outcome. Only an explicit, in-constraint confirmation is 'confirmed'."""
    analysis = conversation.get("analysis") or {}
    data = collected(analysis)
    metadata = conversation.get("metadata") or {}
    phone = metadata.get("phone_call") or {}
    error = metadata.get("error") or {}
    turns = transcript_turns(conversation)
    base = dict(conversation_id=started.conversation_id, call_sid=started.call_sid, patient_name=request.patient_name,
                provider_name=request.provider_name, conversation_status=str(conversation.get("status")),
                call_successful=analysis.get("call_successful"), call_result=phone.get("call_result"),
                termination_reason=_text(metadata.get("termination_reason")) or _text(error.get("message")),
                transcript_summary=analysis.get("transcript_summary"), transcript=turns, data_collection=data,
                call_started_unix=_number(metadata.get("start_time_unix_secs")),
                call_duration_secs=_number(metadata.get("call_duration_secs")))

    ownership = []
    if conversation.get("conversation_id") != started.conversation_id:
        ownership.append("conversation_id_mismatch")
    if agent_id and conversation.get("agent_id") not in (None, agent_id):
        ownership.append("agent_mismatch")
    if started.call_sid and phone.get("call_sid") not in (None, started.call_sid):
        ownership.append("call_sid_mismatch")
    sent = ((conversation.get("conversation_initiation_client_data") or {}).get("dynamic_variables") or {})
    if any(k in sent and sent[k] != v for k, v in request.dynamic_variables().items()
           if k in ("patient_name", "provider_name")):
        ownership.append("dynamic_variables_mismatch")
    if ownership:
        return AppointmentOutcome(status="review_required", reasons=ownership, **base)

    if conversation.get("status") == "failed" or phone.get("call_result") in ("voicemail", "busy", "no_answer", "failed") \
            or not any(t.role == "user" for t in turns):
        reasons = ["call_failed" if conversation.get("status") == "failed" else
                   f"call_{phone['call_result']}" if phone.get("call_result") not in (None, "answered") else "no_receptionist_response"]
        return AppointmentOutcome(status="call_failed", reasons=reasons, **base)

    confirmed = _flag(data.get("appointment_confirmed"))
    failure = _text(data.get("failure_reason"))
    if confirmed is not True:
        reasons = ["not_confirmed" if confirmed is False else "appointment_confirmed_missing"] + ([failure] if failure else [])
        return AppointmentOutcome(status="not_confirmed" if confirmed is False else "review_required", reasons=reasons, **base)

    reasons = []
    day = _day(data.get("appointment_date"), request, {int(y) for t in turns for y in re.findall(r"\b20\d\d\b", t.message)})
    if not day:
        reasons.append("invalid_or_missing_date")
    at = _clock(data.get("appointment_time"))
    if not at:
        reasons.append("invalid_or_missing_time")
    # A timezone is rarely said on a call to a local office. When none was collected the request's zone applies;
    # one that was stated must be valid and must match.
    stated = _text(data.get("appointment_timezone"))
    zone = _zone(stated) if stated else request.timezone
    if not zone:
        reasons.append("invalid_or_missing_timezone")
    elif zone != request.timezone:
        reasons.append("timezone_outside_authorized")
    if not _same_name(_text(data.get("provider_name")), request.provider_name):
        reasons.append("provider_mismatch")
    if failure:
        reasons.append("contradictory_failure_reason")
    # `call_successful` is ElevenLabs' own verdict from the agent's evaluation criteria. It is kept on the outcome for
    # diagnostics and is not a gate: the checks here decide.
    if day:
        if not request.earliest_date <= day <= request.latest_date:
            reasons.append("date_outside_authorized_range")
        if request.weekdays_only and day.weekday() >= 5:
            reasons.append("weekend_not_authorized")
    if at and not request.earliest_time <= at <= request.latest_time:
        reasons.append("time_outside_authorized_window")
    if day and at and zone and any(a <= datetime.combine(day, at, ZoneInfo(zone)) < b for a, b in request.busy):
        reasons.append("calendar_conflict")
    excerpt = confirmation_excerpt(turns)
    if not excerpt:
        reasons.append("no_explicit_receptionist_confirmation")
    elif day and (named := {w for w in WEEKDAYS if re.search(rf"\b{w}\b", excerpt, re.I)}) and WEEKDAYS[day.weekday()] not in named:
        reasons.append("transcript_names_a_different_day")
    elif at and (said := {(t.hour % 12, t.minute) for t in (_clock(m) for m in re.findall(
            r"\b\d{1,2}:\d{2}(?:\s*(?:a\.?m\.?|p\.?m\.?))?|\b\d{1,2}\s*(?:a\.?m\.?|p\.?m\.?)", excerpt, re.I)) if t}) \
            and (at.hour % 12, at.minute) not in said:
        # Compared on the 12-hour clock: "3:30 in the afternoon" carries no AM or PM, and the window check covers the half of day.
        reasons.append("transcript_names_a_different_time")
    fields = dict(appointment_date=day, appointment_time=at, appointment_timezone=zone,
                  confirmation_reference=_text(data.get("confirmation_reference")), evidence_excerpt=excerpt)
    return AppointmentOutcome(status="review_required" if reasons else "confirmed", reasons=reasons, **fields, **base)


class CallLedger:
    """Durable one-call-per-key guard. A key is reserved before dialing, so a crash or ambiguous failure still blocks
    a second call; the stored conversation_id lets a restarted process resume polling instead of redialing."""

    def __init__(self, path):
        self.path = Path(path)
        self._lock = threading.Lock()

    @contextmanager
    def _locked(self):
        """Serialize threads and processes (the smoke test and demo page share the file)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, open(self.path.with_suffix(".lock"), "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _read(self):
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return {}

    def _write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
        tmp.replace(self.path)

    def get(self, key):
        with self._locked():
            return self._read().get(key)

    def reserve(self, key):
        with self._locked():
            data = self._read()
            if key in data:
                raise VoiceDuplicate(f"A call was already initiated for {key} (state: {data[key]['state']})")
            data[key] = {"state": "initiating", "at": datetime.now().astimezone().isoformat()}
            self._write(data)

    def update(self, key, **fields):
        with self._locked():
            data = self._read()
            data[key] = {**data.get(key, {}), **fields, "at": datetime.now().astimezone().isoformat()}
            self._write(data)

    def release(self, key):
        """Only for failures proven to have placed no call."""
        with self._locked():
            data = self._read()
            data.pop(key, None)
            self._write(data)


def place_call(client, ledger, key, request):
    """Reserve the key, dial once, and record the conversation. Definite pre-dial failures free the key."""
    client.config.check(live=True)
    ledger.reserve(key)
    try:
        started = client.start_call(request)
    except VoiceAmbiguous as exc:
        ledger.update(key, state="ambiguous", error=str(exc))
        raise
    except VoiceError:
        ledger.release(key)
        raise
    ledger.update(key, state="pending", conversation_id=started.conversation_id, call_sid=started.call_sid,
                  request_date=str(request.current_date))
    return started
