import os

from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account

SCOPES = [
    # Read/write: sitemaps.submit needs it. Every other Search Console call Helm makes is a read.
    "https://www.googleapis.com/auth/webmasters",
    "https://www.googleapis.com/auth/analytics.readonly",
]


def build_session(path: str) -> AuthorizedSession | None:
    """None when no key is configured yet, so the collector idles instead of crashing."""
    if not path or not os.path.isfile(path):
        return None
    credentials = service_account.Credentials.from_service_account_file(path, scopes=SCOPES)
    return AuthorizedSession(credentials)
