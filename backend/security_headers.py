"""Baseline browser-hardening headers on every backend response.

Route-specific values (for example the OAuth callback's `Referrer-Policy: no-referrer`) win.
HSTS and the HTML Content-Security-Policy belong on the HTTPS reverse proxy that serves the
React build; see docs/deployment.md.
"""
from starlette.middleware.base import BaseHTTPMiddleware

DEFAULTS = {
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'same-origin',
    'Cross-Origin-Opener-Policy': 'same-origin',
}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        for name, value in DEFAULTS.items():
            response.headers.setdefault(name, value)
        return response
