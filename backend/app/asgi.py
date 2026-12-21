"""ASGI server entrypoint (`uvicorn app.asgi:app`).

Kept separate from ``app.main`` so importing ``create_app`` in tests never
triggers database initialization or creates runtime files on import.
"""

from app.main import create_app

app = create_app()
