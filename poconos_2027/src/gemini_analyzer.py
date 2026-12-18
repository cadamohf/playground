"""Gemini Interactions API analyzer for classifying participant emails into structured trip updates."""

from __future__ import annotations

import json
import os
from typing import Any, Literal

from pydantic import BaseModel, Field

DEFAULT_MODEL = "gemini-4-hydrogen"


class EmailTripClassification(BaseModel):
    """Structured extraction from a participant email or payment notification."""

    category: Literal[
        "deposit_confirmed",
        "activity_change_proposal",
        "question_or_general",
        "irrelevant",
    ] = Field(description="Primary category of the email relative to the 2027 Poconos Winter Trip.")
    family_id: Literal["dambroise", "adamoh_faniyan", "gilbert_colon", "unknown"] = Field(
        description="Which family the email pertains to."
    )
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence score from 0.0 to 1.0.")
    deposit_amount_usd: float | None = Field(
        default=None, description="Dollar amount paid if category is deposit_confirmed."
    )
    payment_method: str | None = Field(
        default=None, description="Payment method (e.g., Zelle, Venmo, Cash App, Bank Transfer)."
    )
    activity_summary: str | None = Field(
        default=None, description="Short summary of proposed itinerary or activity change."
    )
    proposed_date: str | None = Field(
        default=None, description="YYYY-MM-DD date if an activity change mentions a date."
    )
    estimated_cost_impact: str | None = Field(
        default=None, description="Estimated budget impact if mentioned."
    )
    rationale: str = Field(description="Brief one-sentence explanation for the classification.")


def analyze_participant_email(
    sender: str,
    subject: str,
    body: str,
    trip_context: dict[str, Any],
    model: str = DEFAULT_MODEL,
) -> EmailTripClassification:
    """Analyze an incoming email using the current google-genai Interactions API."""
    from google import genai

    api_key = os.environ.get("GEMINI_API_KEY")
    client = genai.Client(api_key=api_key) if api_key else genai.Client()

    family_directory = [
        {"family_id": f["family_id"], "name": f["name"], "emails": f["emails"]}
        for f in trip_context.get("families", [])
    ]
    prompt = (
        "You are an automated trip coordinator for the 'Three Families, One Roof: 2027 Poconos Winter Plan' "
        "(Dec 16-21, 2027). Classify the incoming email below.\n\n"
        f"Known families: {json.dumps(family_directory)}\n\n"
        f"Email Sender: {sender}\n"
        f"Email Subject: {subject}\n"
        f"Email Body:\n{body}\n"
    )

    interaction = client.interactions.create(
        model=model,
        input=prompt,
        response_format={
            "type": "text",
            "mime_type": "application/json",
            "schema_": EmailTripClassification.model_json_schema(),
        },
        store=False,
    )
    raw_text = interaction.output_text or "{}"
    return EmailTripClassification.model_validate_json(raw_text)
