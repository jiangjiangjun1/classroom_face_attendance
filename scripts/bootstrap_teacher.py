from __future__ import annotations

from app import create_app
from app.security import ensure_teacher


def bootstrap_teacher() -> None:
    """Idempotently create the configured initial teacher."""
    app = create_app()
    with app.app_context():
        ensure_teacher(app)


def main() -> None:
    bootstrap_teacher()


if __name__ == "__main__":
    main()
