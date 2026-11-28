from __future__ import annotations

from app import create_app
from app.extensions import db
from app.security import ensure_teacher


def bootstrap_database() -> None:
    """Create the current complete schema and idempotently seed the teacher."""
    app = create_app()
    with app.app_context():
        from app import models  # noqa: F401

        db.create_all()
        ensure_teacher(app)


def main() -> None:
    bootstrap_database()


if __name__ == "__main__":
    main()
