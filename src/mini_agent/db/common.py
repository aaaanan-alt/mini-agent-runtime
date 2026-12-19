from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def uid():
    return str(uuid4())


def digest(value):
    return sha256(value.encode()).hexdigest()


async def one(db, stmt):
    row = (await db.execute(stmt)).mappings().first()
    return dict(row) if row else None
