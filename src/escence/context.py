"""Request context for local development before M3 sign-in exists."""

import os
from dataclasses import dataclass

LOCAL_USER_ID = "00000000-0000-0000-0000-000000000001"
LOCAL_HOUSEHOLD_ID = "00000000-0000-0000-0000-000000000002"


@dataclass(frozen=True, slots=True)
class RequestContext:
    """Verified household/user context required by the service layer."""

    household_id: str
    user_id: str
    role: str | None = None
    timezone: str = "UTC"
    household_name: str = "Household"


def local_context() -> RequestContext:
    """Return the seeded local development context."""
    return RequestContext(
        household_id=os.environ.get("ESCENCE_LOCAL_HOUSEHOLD_ID", LOCAL_HOUSEHOLD_ID),
        user_id=os.environ.get("ESCENCE_LOCAL_USER_ID", LOCAL_USER_ID),
        role="owner",
    )
