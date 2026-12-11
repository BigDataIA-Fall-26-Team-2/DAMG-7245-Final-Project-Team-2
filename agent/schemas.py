"""Pydantic models the agent produces (README 5.5 "structured claim", 5.6 "Model output" row).

A StructuredClaim is what the rules or the model read out of one memo sentence. It holds no
verdict: Python decides the verdict from the evidence afterwards. Field names match
validation.claims.LabeledClaim, so the same grading code reads both.
"""
import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from validation.claims import Verdict   # supported | contradicted | ambiguous | insufficient_evidence

PERIOD = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")   # collection month, YYYY-MM

# The three approved measures (validation/definitions.py), plus "delinquency" for a sentence that
# names no single measure, so all three must be checked. None means no approved measure applies.
ClaimMeasure = Literal["late_count", "late_balance", "late_share", "delinquency"]


class StructuredClaim(BaseModel):
    trust: str
    measure: ClaimMeasure | None
    kind: Literal["level", "change"]
    period: str | None = None          # for a level claim
    from_period: str | None = None     # for a change claim
    to_period: str | None = None
    direction: Literal["up", "down", "flat"] | None = None
    value: Decimal | None = Field(default=None, ge=0)   # a level, or the size of a change
    unit: Literal["count", "USD", "percent", "points"] | None = None
    quoted_words: list[str] = []       # exact words of the sentence this reading relied on
    source: Literal["rules", "llm"]

    @field_validator("period", "from_period", "to_period")
    @classmethod
    def _month(cls, v):
        if v is not None and not PERIOD.match(v):
            raise ValueError("period must be YYYY-MM")
        return v

    @model_validator(mode="after")
    def _shape(self):
        if self.kind == "level":
            if self.from_period or self.to_period or self.direction:
                raise ValueError("a level claim has one period and no direction")
        elif self.period:
            raise ValueError("a change claim uses from_period and to_period, not period")
        return self

    def quotes_appear_in(self, sentence: str) -> bool:
        """README 5.6: quoted words must appear exactly in the memo sentence."""
        return all(q and q in sentence for q in self.quoted_words)


class MemoContext(BaseModel):
    """What the memo itself says: which trust, and which collection month it reports on.
    A sentence that leaves out the trust or the month is read in this context (README 5.5)."""
    trust_id: str                      # SEC CIK, the key of the evidence records
    trust: str                         # short name used in memos and labels, e.g. "CarMax 2019-1"
    period: str                        # the memo's collection month, YYYY-MM

    @field_validator("period")
    @classmethod
    def _month(cls, v):
        if not PERIOD.match(v):
            raise ValueError("period must be YYYY-MM")
        return v


class ClaimVerdict(BaseModel):
    """The verdict Python gives one structured claim, with the evidence it used."""
    verdict: Verdict
    reason: str
    evidence_ids: list[str] = []
