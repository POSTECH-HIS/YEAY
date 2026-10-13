"""Entry point: `python -m app` (binds to TOPICFLOW_HOST, default 127.0.0.1)."""

import logging

import uvicorn

from .config import Settings
from .main import create_app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # keep request URLs out of logs
    settings = Settings.from_env()
    if settings.host not in {"127.0.0.1", "localhost", "::1"}:
        logging.getLogger("topicflow").warning(
            "Binding to non-loopback host %s: the API has no authentication. Do not expose it publicly.",
            settings.host,
        )
    # access_log=False: request paths contain session ids, which must not be logged.
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, access_log=False)


if __name__ == "__main__":
    main()
