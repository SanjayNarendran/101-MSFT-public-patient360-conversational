"""The action state machine (SPEC 3.5): which state can follow which, and what each verb may do.

    drafted ──approve──> approved ──submit──> submitted ──(target system)──> acknowledged ──> done
       │                    │                     │                              │            │
       │                    └──withdraw──┐        └──> rejected ──retry──> retrying ──> submitted
       ├──withdraw──> withdrawn <────────┘                ^                                   │
       └──submit (auto tier, Auto mode, after the veto window)                                │
    acknowledged and done ──(a new reversing action completes)──> reversed <──────────────────┘

- Withdrawal is allowed only before submission (drafted, approved). After submission an action can only be reversed,
  and a reversal is a new action of its own; the original moves to `reversed` when that action is done.
- `acknowledged` can still turn into `rejected`: a clearinghouse can forward a claim (277CA A1) that the payer then
  rejects, and a registrar can accept a task and then find the certificate already registered.
- A retry resends the same action with a fix (`retrying`, then `submitted` again); the target system answers again.
"""
from __future__ import annotations

STATES = ("drafted", "approved", "submitted", "acknowledged", "rejected", "retrying", "done", "withdrawn", "reversed")

TRANSITIONS: dict[str, tuple[str, ...]] = {
    "drafted": ("approved", "submitted", "withdrawn"),
    "approved": ("submitted", "withdrawn"),
    "submitted": ("acknowledged", "rejected"),
    "acknowledged": ("done", "rejected", "reversed"),
    "rejected": ("retrying",),
    "retrying": ("submitted",),
    "done": ("reversed",),
    "withdrawn": (),
    "reversed": (),
}

BEFORE_SUBMISSION = frozenset({"drafted", "approved"})
IN_FLIGHT = frozenset({"submitted", "acknowledged", "retrying"})
FINAL = frozenset({"withdrawn", "reversed"})
SETTLED = frozenset({"done", "withdrawn", "reversed"})

VERBS = ("approve", "withdraw", "submit", "retry", "reverse")
VERB_FROM: dict[str, tuple[str, ...]] = {
    "approve": ("drafted",),
    "withdraw": ("drafted", "approved"),
    "submit": ("approved", "drafted"),
    "retry": ("rejected",),
    "reverse": ("acknowledged", "done"),
}


class IllegalTransition(ValueError):
    """A state change the machine doesn't allow. `code` is short and stable for the API; the message says what to do."""

    def __init__(self, message: str, code: str = "illegal_transition", state: str | None = None,
                 to: str | None = None, verb: str | None = None):
        super().__init__(message)
        self.code, self.state, self.to, self.verb = code, state, to, verb

    def payload(self) -> dict:
        return {"error": self.code, "message": str(self), "state": self.state, "to": self.to, "verb": self.verb}


def allowed(state: str, to: str) -> bool:
    return to in TRANSITIONS.get(state, ())


def check(state: str, to: str) -> None:
    """Raise IllegalTransition unless `to` may follow `state`."""
    if state not in TRANSITIONS:
        raise IllegalTransition(f"Unknown state {state!r}.", "unknown_state", state, to)
    if to not in STATES:
        raise IllegalTransition(f"Unknown state {to!r}.", "unknown_state", state, to)
    if not allowed(state, to):
        if to == "withdrawn" and state not in BEFORE_SUBMISSION and state not in FINAL:
            raise IllegalTransition(
                f"This action was submitted, so it can't be withdrawn; reverse it with a new action instead "
                f"(state {state}).", "submitted_already", state, to)
        raise IllegalTransition(f"An action can't go from {state} to {to}.", "illegal_transition", state, to)


def check_verb(verb: str, state: str) -> None:
    """Raise IllegalTransition unless `verb` applies to an action in `state` (tier and mode are checked by the engine)."""
    if verb not in VERB_FROM:
        raise IllegalTransition(f"Unknown verb {verb!r}; use one of {', '.join(VERBS)}.", "unknown_verb", state, None,
                                verb)
    if state in VERB_FROM[verb]:
        return
    messages = {
        "approve": {"approved": "This action is already approved.",
                    "withdrawn": "This action was withdrawn; draft it again to approve it."},
        "withdraw": {"withdrawn": "This action is already withdrawn."},
        "submit": {"submitted": "This action is already submitted; the target system's answer is on its way.",
                   "acknowledged": "The target system has already acknowledged this action.",
                   "rejected": "The target system rejected this action; retry it with the fix.",
                   "retrying": "This action is being sent again.",
                   "withdrawn": "This action was withdrawn and can't be sent."},
        "retry": {"submitted": "This action is waiting for the target system's answer; there is nothing to retry yet.",
                  "drafted": "Only a rejected action can be retried.",
                  "approved": "Only a rejected action can be retried."},
        "reverse": {"drafted": "This action hasn't been submitted; withdraw it instead.",
                    "approved": "This action hasn't been submitted; withdraw it instead.",
                    "submitted": "Wait for the target system to acknowledge this action, then reverse it.",
                    "retrying": "Wait for the target system to acknowledge this action, then reverse it.",
                    "rejected": "The target system rejected this action, so there is nothing to reverse.",
                    "reversed": "This action is already reversed."},
    }
    if verb == "withdraw" and state not in BEFORE_SUBMISSION and state not in FINAL:
        raise IllegalTransition("This action was submitted, so it can't be withdrawn; reverse it with a new action "
                                "instead.", "submitted_already", state, "withdrawn", verb)
    past = {"approve": "approved", "withdraw": "withdrawn", "submit": "submitted", "retry": "retried",
            "reverse": "reversed"}[verb]
    msg = messages.get(verb, {}).get(state) or f"An action in state {state} can't be {past}."
    raise IllegalTransition(msg, "illegal_transition", state, None, verb)
