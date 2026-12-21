"""Allow running via ``python -m a11y_night_auditor``."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
