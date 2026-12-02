"""How many people will actually come: a range, not a promise.

An RSVP is the truth: a yes counts 1 and a no counts 0. Until a guest answers, their household's
`Household.likelihood` stands in for it, through `Household.LIKELIHOOD_BANDS`: each pending guest adds the
tier's low share to the low end and its high share to the high end. The expected number is the midpoint.

Estimates are for one event (its invited guests) or, before any RSVP event exists, the whole guest list.
`headline_event()` picks which, the same way for the dashboard and the guest list editor.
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

    def __add__(self, other: Estimate) -> Estimate:
        return Estimate(
            yes=self.yes + other.yes,
            no=self.no + other.no,
            pending={
                tier: self.pending.get(tier, 0) + other.pending.get(tier, 0) for tier in Household.Likelihood.values
            },
        )

    @property
    def pending_total(self) -> int:
        return sum(self.pending.values())

    @property
    def guests(self) -> int:
        return self.yes + self.no + self.pending_total

    @property
    def low(self) -> int:
        bands = Household.LIKELIHOOD_BANDS
        return self.yes + math.floor(sum(n * bands[tier][0] for tier, n in self.pending.items()) + 1e-9)

    @property
    def high(self) -> int:
        bands = Household.LIKELIHOOD_BANDS
        return self.yes + math.ceil(sum(n * bands[tier][1] for tier, n in self.pending.items()) - 1e-9)

    @property
    def midpoint(self) -> float:
        """The unrounded expected number, so shares across sides add up."""
        bands = Household.LIKELIHOOD_BANDS
        return self.yes + sum(n * (bands[tier][0] + bands[tier][1]) / 2 for tier, n in self.pending.items())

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


def estimates_by_side(event: Event | None = None) -> dict[str, Estimate]:
    """One estimate per `Household.Side`: the event's invited guests, or with no event the whole list."""
    result = {side: Estimate(pending=dict.fromkeys(Household.Likelihood.values, 0)) for side in Household.Side.values}
    if event is None:
        pending = Guest.objects.all()
    else:
        answers = (
            Rsvp.objects.filter(event=event, guest__household__invited_events=event)
            .values("guest__household__side", "attending")
            .annotate(n=Count("id"))
            .order_by()
        )
        for row in answers:
            estimate = result[row["guest__household__side"]]
            if row["attending"]:
                estimate.yes += row["n"]
            else:
                estimate.no += row["n"]
        pending = Guest.objects.filter(household__invited_events=event).exclude(rsvps__event=event)
    rows = pending.values("household__side", "household__likelihood").annotate(n=Count("id")).order_by()
    for row in rows:
        result[row["household__side"]].pending[row["household__likelihood"]] += row["n"]
    return result


def attendance_estimate(event: Event) -> Estimate:
    """The estimate for one event: its invited guests (household invitation × guests), answered or not."""
    return sum(estimates_by_side(event).values(), Estimate())


def guest_list_estimate() -> Estimate:
    """The estimate for the whole guest list, before any event is set up: every guest is pending."""
    return sum(estimates_by_side(None).values(), Estimate())


def headline_event(events=None) -> Event | None:
    """The event the summary numbers are about: the reception, else the first RSVP event (as seating picks)."""
    events = list(Event.objects.filter(rsvp_required=True)) if events is None else list(events)
    return next((event for event in events if event.slug == "reception"), events[0] if events else None)


def side_breakdown(event: Event | None) -> dict:
    """Per side: guests on the list, expected attendees, and each side's share of both.

    The two shares are the Sarah : Frank : both ratio on paper and once likelihoods are applied.
    """
    by_side = estimates_by_side(event)
    total = sum(by_side.values(), Estimate())
    rows = []
    for side, label in Household.Side.choices:
        estimate = by_side[side]
        rows.append(
            {
                "side": side,
                "label": label,
                "estimate": estimate,
                "list_share": round(100 * estimate.guests / total.guests) if total.guests else 0,
                "expected_share": round(100 * estimate.midpoint / total.midpoint) if total.midpoint else 0,
            }
        )
    return {"event": event, "rows": rows, "total": total}
