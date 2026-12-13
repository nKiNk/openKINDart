from __future__ import annotations

PUBLIC_PATHS = {"/health", "/logo", "/favicon.ico",
                "/auth/login", "/auth/callback", "/auth/logout", "/auth/me"}


def is_public(path: str) -> bool:
    return path in PUBLIC_PATHS or path.startswith("/auth/")
