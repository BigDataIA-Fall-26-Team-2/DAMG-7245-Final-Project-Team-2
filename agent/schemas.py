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
    # A level, or for a change claim the size of the change. Kept with the digits the sentence
    # used ("5.98" stays 5.98, "$14.0 million" is 1.40E+7), since claims are checked at that precision.
    value: Decimal | None = Field(default=None, ge=0)
    unit: Literal["count", "USD", "percent", "points"] | None = None
    # For a change claim: "fell by $X" gives the size of the change; "fell to $X" gives the level
    # reached in to_period ("new_level"), and both the direction and that level are checked.
    change_value: Literal["size", "new_level"] = "size"
    # "more than 1,300 loans": the value is a bound, not an exact figure.
    bound: Literal["above", "at_least", "below", "at_most"] | None = None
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
        # A claim about a measure must say which months it covers, or it cannot be looked up.
        # Claims with no approved measure (advice, forecasts) are never looked up, so need none.
        if self.measure is not None:
            if self.kind == "level" and not self.period:
                raise ValueError("a level claim needs a period")
            if self.kind == "change" and not (self.from_period and self.to_period):
                raise ValueError("a change claim needs from_period and to_period")
        if self.from_period and self.to_period and self.from_period >= self.to_period:
            raise ValueError("from_period must be before to_period")
        if self.bound and self.value is None:
            raise ValueError("a bound needs a value")
        if self.change_value == "new_level" and (self.kind != "change" or self.direction is None
                                                 or self.value is None):
            raise ValueError("a new level is a change claim with a direction and a value")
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
