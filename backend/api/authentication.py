"""Session authentication that answers 401 (not 403) when signed out.

DRF's ``SessionAuthentication`` gives no ``WWW-Authenticate`` header, so DRF
turns "not signed in" into 403, which the UI cannot tell apart from "role too
low". Supplying a header makes it a proper 401. CSRF is still enforced for
every signed-in, state-changing request.
"""

from __future__ import annotations

from rest_framework.authentication import SessionAuthentication


class AthenaSessionAuthentication(SessionAuthentication):
    def authenticate_header(self, request) -> str:
        return 'Session realm="athena"'
