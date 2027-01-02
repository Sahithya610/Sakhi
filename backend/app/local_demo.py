"""Loopback-only demo. Only simulated OTP needs a private interactive console."""
import sys
from threading import Thread
from uuid import UUID

import uvicorn

from app.main import app, settings
from app.services.delivery import SimulatedDelivery


def console(provider):
    while True:
        try:
            key = UUID(input("Local demo: enter challenge UUID to read once > ").strip())
        except ValueError:
            continue
        except EOFError:
            return
        print("Simulated delivery:", provider.take(key) or "Unavailable", flush=True)


def main():
    simulated = settings.otp_provider == "simulated"
    if settings.environment != "development" or not (settings.local_password_auth or simulated):
        raise SystemExit("Enable local authentication in development.")
    if settings.cookie_secure:
        raise SystemExit("Local HTTP requires local cookie settings.")
    if simulated:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise SystemExit("Use a private development terminal with local HTTP demo settings.")
        app.state.delivery = SimulatedDelivery()
        Thread(target=console, args=(app.state.delivery,), daemon=True).start()
    app.state.password_demo = settings.local_password_auth
    uvicorn.run(app, host="127.0.0.1", port=8000, proxy_headers=False, access_log=False,
                workers=1, log_level="warning")


if __name__ == "__main__":
    main()
