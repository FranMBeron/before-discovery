"""In-memory token accounting for one trial of arm C."""
from dataclasses import dataclass
from typing import Optional


def _check_id(value: str) -> None:
    if type(value) is not str or not value.strip():
        raise ValueError("expected a nonempty identifier")


def _check_positive(tokens: int) -> None:
    if type(tokens) is not int or tokens <= 0:
        raise ValueError("expected a positive integer token count")


@dataclass(frozen=True)
class ActionId:
    trial_id: str
    key: str

    def __post_init__(self):
        _check_id(self.trial_id)
        _check_id(self.key)


@dataclass
class _Reservation:
    tokens: int
    used: Optional[int] = None


class TrialBudget:
    """Single-writer budget. Identical retries return False without changing state."""

    def __init__(self, trial_id: str, token_limit: int):
        _check_id(trial_id)
        _check_positive(token_limit)
        self._trial_id = trial_id
        self._limit = token_limit
        self._actions: dict[ActionId, _Reservation] = {}
        self._reserved = 0
        self._spent = 0

    @property
    def reserved(self) -> int:
        return self._reserved

    @property
    def spent(self) -> int:
        return self._spent

    @property
    def remaining(self) -> int:
        return self._limit - self._spent - self._reserved

    def validate_owner(self, action: ActionId) -> None:
        if type(action) is not ActionId or action.trial_id != self._trial_id:
            raise ValueError("expected an action ID belonging to this trial")

    def _lookup(self, action: ActionId) -> Optional[_Reservation]:
        self.validate_owner(action)
        return self._actions.get(action)

    def reserve(self, action: ActionId, tokens: int) -> bool:
        """Hold a maximum token cost. Only a new reservation returns True."""
        _check_positive(tokens)
        prior = self._lookup(action)
        if prior is not None:
            if prior.tokens != tokens:
                raise ValueError("conflicting reservation for this action")
            return False
        if tokens > self.remaining:
            raise ValueError("insufficient tokens remaining in trial")
        self._actions[action] = _Reservation(tokens)
        self._reserved += tokens
        return True

    def close(self, action: ActionId, used_tokens: int) -> bool:
        """Charge measured usage once, including failed work. Unknown usage stays pending."""
        reservation = self._lookup(action)
        if reservation is None:
            raise ValueError("unknown action")
        if type(used_tokens) is not int or not 0 <= used_tokens <= reservation.tokens:
            raise ValueError("expected measured token usage within the reservation")
        if reservation.used is not None:
            if reservation.used != used_tokens:
                raise ValueError("conflicting receipt for this action")
            return False
        reservation.used = used_tokens
        self._reserved -= reservation.tokens
        self._spent += used_tokens
        return True
