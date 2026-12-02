"""How many people will actually come: a range, not a promise.

An RSVP is the truth: a yes counts 1 and a no counts 0. Until a guest answers, their household's
`Household.likelihood` stands in for it, through `Household.LIKELIHOOD_BANDS`: each pending guest adds the
tier's low share to the low end and its high share to the high end. The expected number is the midpoint.
"""

import math
from dataclasses import dataclass, field

from django.db.models import Count

from guests.models import Event, Guest, Household, Rsvp


@dataclass
class Estimate:
    yes: int = 0
    no: int = 0
    #: Pending guests per likelihood tier, in `Household.Likelihood` order.
    pending: dict[str, int] = field(default_factory=dict)

    @property
    def pending_total(self) -> int:
        return sum(self.pending.values())

    @property
    def low(self) -> int:
        bands = Household.LIKELIHOOD_BANDS
        return self.yes + math.floor(sum(n * bands[tier][0] for tier, n in self.pending.items()) + 1e-9)

    @property
    def high(self) -> int:
        bands = Household.LIKELIHOOD_BANDS
        return self.yes + math.ceil(sum(n * bands[tier][1] for tier, n in self.pending.items()) - 1e-9)

    @property
    def expected(self) -> int:
        return round((self.low + self.high) / 2)

    @property
    def tiers(self) -> list[dict]:
        """One row per tier for the template: label, pending guests, and the share we assume."""
        rows = []
        for value, label in Household.Likelihood.choices:
            low, high = Household.LIKELIHOOD_BANDS[value]
            rows.append(
                {
                    "value": value,
                    "label": label,
                    "pending": self.pending.get(value, 0),
                    "band": f"{round(low * 100)}–{round(high * 100)}%",
                }
            )
        return rows


def attendance_estimate(event: Event) -> Estimate:
    """The estimate for one event: its invited guests (household invitation × guests), answered or not."""
    answers = {
        row["attending"]: row["n"]
        for row in Rsvp.objects.filter(event=event, guest__household__invited_events=event)
        .values("attending")
        .annotate(n=Count("id"))
        .order_by()
    }
    pending_rows = (
        Guest.objects.filter(household__invited_events=event)
        .exclude(rsvps__event=event)
        .values("household__likelihood")
        .annotate(n=Count("id"))
        .order_by()
    )
    by_tier = {row["household__likelihood"]: row["n"] for row in pending_rows}
    return Estimate(
        yes=answers.get(True, 0),
        no=answers.get(False, 0),
        pending={tier: by_tier.get(tier, 0) for tier in Household.Likelihood.values},
    )


def guest_list_estimate() -> Estimate:
    """The estimate for the whole guest list, before any event is set up: every guest is pending."""
    rows = Guest.objects.values("household__likelihood").annotate(n=Count("id")).order_by()
    by_tier = {row["household__likelihood"]: row["n"] for row in rows}
    return Estimate(pending={tier: by_tier.get(tier, 0) for tier in Household.Likelihood.values})
