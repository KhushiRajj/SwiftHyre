from __future__ import annotations

from typing import Callable, TypeVar

from flask import current_app, g, has_request_context

T = TypeVar('T')


def _uses_request_scoped_services() -> bool:
    return has_request_context() and bool((current_app.config.get('DATABASE_URL') or '').strip())


def get_or_create_service(key: str, factory: Callable[[], T]) -> T:
    """Return a request-scoped service in Postgres mode or app-scoped otherwise."""
    if _uses_request_scoped_services():
        services = getattr(g, '_swifthire_services', None)
        if services is None:
            services = {}
            g._swifthire_services = services
        service = services.get(key)
        if service is None:
            service = factory()
            services[key] = service
        return service

    service = current_app.extensions.get(key)
    if service is None:
        service = factory()
        current_app.extensions[key] = service
    return service
