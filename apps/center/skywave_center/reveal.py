"""What the screen has shown the kid so far. Command Center starts almost empty and adds one thing at a time, as the
kid does what Mission 1 asks, so the next thing to do is always clear and every new button is something earned.

In order (each step needs the ones before it):

    awake   the Mission 1 code from the book has been typed: the Sky Command card appears
    moons   the NASA picture has been opened: the moon row (and through it the sky calendar) appears
    alarm   the sky calendar has been opened: the Sky Command tour is done, and the alarm button appears
    tonight an alarm has been saved: the home screen says tonight's one thing to look for
    more    level 1's star (finished setup, an alarm set and silenced, the tour): everything else appears

Worked out from the event log, so it is the same after a restart, a USB restore or a "new explorer" (who starts the
reveals again; the code stays typed, the hardware is still on). A grown-up's "Mark done" counts like doing it.

Two things are never hidden from a household that needs them: the alarm button while an alarm is switched on, and
everything once a later mission's code has been typed.
"""
from __future__ import annotations

from . import progress, unlock

ALL = {"awake": True, "moons": True, "alarm": True, "tonight": True, "more": True}


def reveal(kit: dict, events: list[dict], star1: bool, alarm_on: bool = False) -> dict[str, bool]:
    """`star1` is whether Mission 1's level 1 star is lit (from the progress engine); `alarm_on`, whether any alarm
    is set to ring."""
    mine = progress.explorer_events(events)
    awake = unlock.first_woken(kit, events)
    if awake and any(e["kind"] == "unlock" and e.get("key") != "1" for e in events):
        return dict(ALL)
    tour = progress.marked(mine, "m01-l1-tour")
    moons = awake and (progress.saw(mine, "apod") or tour or star1)
    alarm = (moons and (progress.saw(mine, "calendar") or tour or progress.marked(mine, "m01-l1-alarm") or star1)
             or awake and alarm_on)
    tonight = moons and alarm and (progress.saw(mine, "alarm-saved") or progress.marked(mine, "m01-l1-alarm") or star1)
    more = alarm and star1
    return {"awake": awake, "moons": moons, "alarm": alarm, "tonight": tonight, "more": more}
