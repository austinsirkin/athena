"""Container HEALTHCHECK: GET https://127.0.0.1:8000/healthz.

The certificate is issued for the service name, not the loopback address used
here, so this local probe skips verification. It only checks liveness and
sends no data.
"""

import ssl
import sys
import urllib.request


def main() -> int:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # noqa: S323 - loopback liveness probe only
    request = urllib.request.Request(
        "https://127.0.0.1:8000/healthz", headers={"Host": "localhost"}
    )
    try:
        with urllib.request.urlopen(request, timeout=2, context=context) as response:  # noqa: S310
            return 0 if response.status == 200 else 1
    except OSError:
        return 1


if __name__ == "__main__":
    sys.exit(main())
