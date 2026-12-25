"""The one door to the agents. With a model key they are model calls (`model.py`); without one, rules (`rules.py`).

Both modules define the same functions. Every caller passes the step context first:

    intake(ctx, submission) -> IntakeOutput
    survey(ctx, issues, geometry, declared_area_ha, tried) -> RepairPlan
    scout(ctx, view) -> EvidencePlan
    read_record(ctx, image, media_type) -> LandRecordExtraction | None        None: could not be read
    look_at_photo(ctx, image, media_type) -> PhotoAssessment | None
    narrate(ctx, decision, facts, evidence, documents, precedents) -> AdjudicationNarrative | None
    challenge(ctx, narrative, facts, evidence, documents) -> ChallengeReport
    write_outreach(ctx, request, language, history) -> OutreachMessage
    read_reply(ctx, message, pending) -> FarmerReplyParse
"""
from __future__ import annotations

from types import ModuleType

from ..config import settings
from ..db import store


def agents() -> ModuleType:
    if settings().models_enabled:
        from . import model
        return model
    from . import rules
    return rules


def model_name(kind: str = "fast") -> str:
    s = settings()
    if not s.models_enabled:
        return "none"
    return {"fast": s.model_fast, "reasoning": s.model_reasoning,
            "challenger": s.model_challenger or s.model_reasoning}[kind]


def budget_left(plot_id: str) -> int:
    with store.tx() as c:
        return settings().plot_token_budget - store.tokens_used(c, plot_id)
