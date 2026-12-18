"""SEC request settings shared by the filing preview and data pipeline."""
import os

MAX_REQUESTS_PER_SECOND = 8


def user_agent() -> str:
    return os.getenv("RTL_SEC_USER_AGENT", "").strip() or "ReadTheLoans-course-project research@example.com"
