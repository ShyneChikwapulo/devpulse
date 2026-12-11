from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from devpulse.db.models import RepositoryCursor


def get_cursor(session: Session, owner_id: str, repository: str) -> RepositoryCursor | None:
    return session.get(RepositoryCursor, (owner_id, repository))


def save_cursor(session: Session, owner_id: str, repository: str, branch: str, sha: str) -> None:
    """Remember the last commit read from a repository, creating the row the first time."""
    statement = insert(RepositoryCursor).values(
        owner_id=owner_id, repository=repository, branch=branch, last_sha=sha
    )
    session.execute(
        statement.on_conflict_do_update(
            index_elements=["owner_id", "repository"],
            set_={"branch": branch, "last_sha": sha, "updated_at": func.now()},
        )
    )
