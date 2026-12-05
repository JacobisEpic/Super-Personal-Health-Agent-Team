from datetime import date
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Id = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[a-zA-Z0-9_.:-]+$")]
Text = Annotated[str, Field(min_length=1, max_length=4000)]
Variant = Literal["main", "followup_confirmed", "no_care_plan", "no_pollen"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PlanItem(Model):
    external_item_id: Id
    action_type: Literal["arrange_followup"]
    instruction: Text
    due_date: date
    trigger_conditions: list[Text] = Field(default_factory=list, max_length=8)


class Payload(Model):
    text: Text
    care_plan_items: list[PlanItem] = Field(default_factory=list, max_length=12)
    plan_item_id: Id | None = None
    task_id: Id | None = None
    appointment_at: AwareDatetime | None = None
    correction_of: Id | None = None
    device_id: Id | None = None
    observation_type: Literal["sleep_duration", "step_count", "resting_heart_rate"] | None = None
    value: float | None = None
    unit: Annotated[str, Field(min_length=1, max_length=20)] | None = None


class Event(Model):
    schema_version: Literal[1]
    profile_id: Id
    source_type: Literal["ehr", "patient", "environment", "mock_provider", "wearable", "care_team"]
    source_name: Annotated[str, Field(min_length=1, max_length=120)]
    external_id: Id
    event_type: Literal["clinical_fact", "clinical_encounter", "care_plan", "environment_observation",
                        "patient_observation", "provider_confirmation", "memory_correction", "wearable_observation",
                        "visit_report"]
    occurred_at: AwareDatetime
    payload: Payload

    @model_validator(mode="after")
    def validate_adapter(self):
        kinds = {"ehr": {"clinical_fact", "clinical_encounter", "care_plan"},
                 "patient": {"patient_observation", "memory_correction"},
                 "environment": {"environment_observation"}, "mock_provider": {"provider_confirmation"},
                 "wearable": {"wearable_observation"}, "care_team": {"visit_report"}}
        if self.event_type not in kinds[self.source_type]:
            raise ValueError("Event type is incompatible with source adapter")
        if bool(self.payload.care_plan_items) != (self.event_type == "care_plan"):
            raise ValueError("Only care plans carry nonempty care_plan_items")
        if len({i.external_item_id for i in self.payload.care_plan_items}) != len(self.payload.care_plan_items):
            raise ValueError("Duplicate care plan item")
        if (self.event_type == "memory_correction") != bool(self.payload.correction_of):
            raise ValueError("A correction must reference a patient memory")
        confirmation = self.event_type == "provider_confirmation"
        if confirmation != bool(self.payload.plan_item_id) or confirmation != bool(self.payload.appointment_at):
            raise ValueError("Confirmation requires a plan item and appointment time")
        if self.payload.task_id and not confirmation:
            raise ValueError("Task reference is for provider confirmation only")
        wearable = self.event_type == "wearable_observation"
        if wearable != bool(self.payload.device_id and self.payload.observation_type):
            raise ValueError("Wearable observations require device_id and observation_type")
        if not wearable and (self.payload.value is not None or self.payload.unit):
            raise ValueError("Measured values are for wearable observations only")
        return self


class Chat(Model):
    message: Text
    client_message_id: Id


class Action(Model):
    client_action_id: Id


class Approval(Action):
    expected_revision: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    # voice places one real phone call to the server-configured demo number; it is never the default.
    transport: Literal["simulated", "voice"] = "simulated"


class ChangedTime(Action):
    """Renewed approval for the appointment a call returned when it differs from the approved request."""
    proposed_at: AwareDatetime


class Confirmation(Action):
    profile_id: Id
    task_id: Id


class SlotChoice(Model):
    """One exact appointment (`slot_id`), or mode "constraints": any time inside the patient's scheduling constraints."""
    slot_id: Id | None = None
    mode: Literal["slot", "constraints"] = "slot"

    @model_validator(mode="after")
    def one_choice(self):
        if (self.mode == "slot") != bool(self.slot_id):
            raise ValueError("Send slot_id for an exact appointment, or mode=constraints without one")
        return self


class ProviderStatus(Model):
    status: Literal["online", "offline"]


class Reset(Model):
    variant: Variant = "main"


class Advance(Model):
    checkpoint: Literal["next_morning"] = "next_morning"


class Review(Model):
    reason: Annotated[str, Field(max_length=200)] = "manual"


class Fact(Model):
    kind: Literal["episodic", "semantic"]
    category: Literal["symptom", "routine", "observation", "preference"]
    canonical_key: Id
    source_excerpt: Text
    frequency: str | None = Field(default=None, max_length=80)
    time_window: str | None = Field(default=None, max_length=100)
    correction_of: Id | None = None


class Quotation(Model):
    source_id: Id
    excerpt: Text


class ChatOutput(Model):
    facts: list[Fact] = Field(max_length=5)
    reply: Literal["recall", "recorded", "unknown", "care_status", "acknowledge", "coordinate"]
    reply_evidence_ids: list[Id] = Field(max_length=10)
    quotations: list[Quotation] = Field(default_factory=list, max_length=5)
    response_text: str | None = Field(default=None, min_length=1, max_length=900)
    task_id: Id | None = None
    prepare_followup: bool = False
    # Read-only tools the model asks the runtime to run for an open follow-up. The runtime validates and executes them.
    tools: list[Literal["get_primary_care_provider", "get_insurance_coverage", "check_eligibility", "check_network",
                        "get_scheduling_preferences", "find_appointments"]] = Field(default_factory=list, max_length=6)


class Reference(Model):
    id: Id
    memory_id: Id | None = None
    role: Literal["clinician_instruction", "patient_report", "possible_context"]


class Proposal(Model):
    kind: Literal["care_gap"]
    action_type: Literal["arrange_followup"]
    plan_item_id: Id
    evidence: list[Reference] = Field(min_length=1, max_length=10)
    recommendation: str | None = Field(default=None, min_length=1, max_length=900)


class ReviewOutput(Model):
    candidates: list[Proposal] = Field(max_length=5)


class FollowupSelection(Model):
    plan_item_id: Id
    citation_numbers: list[Annotated[int, Field(ge=1)]] = Field(max_length=9)
    recommendation: str = Field(min_length=1, max_length=900)


class ReviewSelections(Model):
    candidates: list[FollowupSelection] = Field(max_length=5)


class GroundingCheck(Model):
    supported: bool
