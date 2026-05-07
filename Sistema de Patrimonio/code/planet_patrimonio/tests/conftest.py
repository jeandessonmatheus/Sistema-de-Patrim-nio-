import os
import sys

import pytest

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from app import app  # noqa: E402
from models import db, LoginAttemptState, RateLimitBucket  # noqa: E402


@pytest.fixture(autouse=True)
def clear_persistent_rate_limits():
    """Mantem os testes independentes do estado persistente de rate limit."""
    with app.app_context():
        RateLimitBucket.query.delete(synchronize_session=False)
        LoginAttemptState.query.delete(synchronize_session=False)
        db.session.commit()
    yield

