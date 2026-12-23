"""The action state machine: every legal and illegal transition, and what each verb allows."""
from __future__ import annotations

import itertools

import pytest

from ccc.actions import states
from ccc.actions.states import IllegalTransition

LEGAL = {
    ("drafted", "approved"), ("drafted", "submitted"), ("drafted", "withdrawn"),
    ("approved", "submitted"), ("approved", "withdrawn"),
    ("submitted", "acknowledged"), ("submitted", "rejected"),
    ("acknowledged", "done"), ("acknowledged", "rejected"), ("acknowledged", "reversed"),
    ("rejected", "retrying"),
    ("retrying", "submitted"),
    ("done", "reversed"),
}


@pytest.mark.parametrize("frm,to", list(itertools.product(states.STATES, states.STATES)))
def test_every_transition(frm, to):
    if (frm, to) in LEGAL:
        states.check(frm, to)
        assert states.allowed(frm, to)
    else:
        with pytest.raises(IllegalTransition):
            states.check(frm, to)
        assert not states.allowed(frm, to)


def test_withdrawal_only_before_submission():
    for s in states.STATES:
        if s in ("drafted", "approved"):
            states.check(s, "withdrawn")
            states.check_verb("withdraw", s)
        elif s not in ("withdrawn",):
            with pytest.raises(IllegalTransition) as e:
                states.check(s, "withdrawn")
            if s != "reversed":
                assert e.value.code == "submitted_already" and "reverse" in str(e.value)


def test_withdrawn_and_reversed_are_final():
    assert states.TRANSITIONS["withdrawn"] == () and states.TRANSITIONS["reversed"] == ()


@pytest.mark.parametrize("verb,allowed", [
    ("approve", {"drafted"}), ("withdraw", {"drafted", "approved"}), ("submit", {"drafted", "approved"}),
    ("retry", {"rejected"}), ("reverse", {"acknowledged", "done"}),
])
def test_verbs(verb, allowed):
    for s in states.STATES:
        if s in allowed:
            states.check_verb(verb, s)
        else:
            with pytest.raises(IllegalTransition) as e:
                states.check_verb(verb, s)
            assert e.value.verb == verb and str(e.value)


def test_unknown_states_and_verbs():
    with pytest.raises(IllegalTransition):
        states.check("drafted", "paid")
    with pytest.raises(IllegalTransition):
        states.check("pending", "approved")
    with pytest.raises(IllegalTransition):
        states.check_verb("cancel", "drafted")
