"""The reusable schema must retain neither committed data nor sequence state."""
import pytest
from sqlalchemy import func, select

from app.iam.models import User


@pytest.mark.asyncio
@pytest.mark.parametrize("repeat", [1, 2])
async def test_committed_accounts_do_not_leak_between_cases(database, account, repeat):
    async with database.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(User)) == 0
    # Same unique email/username in both cases, real registration and login.
    created = await account("isolationprobe")
    assert created.user["id"] == 1


def test_test_hashing_still_verifies_and_rejects_passwords():
    from app.core.security import get_password_hash, verify_password

    hashed = get_password_hash("synthetic-password")
    assert hashed.startswith("$2b$04$")
    assert verify_password("synthetic-password", hashed)
    assert not verify_password("wrong-password", hashed)


def test_production_password_cost_is_not_lowered_by_test_fixtures():
    import subprocess
    import sys

    # A plain interpreter does not load pytest's autouse fixtures.
    value = subprocess.check_output([sys.executable, "-c",
        "from app.core.security import pwd_context; print(pwd_context.handler('bcrypt').default_rounds)"], text=True)
    assert value.strip() == "12"
