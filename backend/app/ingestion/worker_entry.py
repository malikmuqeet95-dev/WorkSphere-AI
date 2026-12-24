"""Build an encoded internal PostgreSQL URL from Docker-only environment."""

import os

from sqlalchemy import URL


def main():
    url = URL.create(
        "postgresql+psycopg",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host="postgres",
        port=5432,
        database=os.environ["POSTGRES_DB"],
    )
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    os.execvp(
        "celery",
        [
            "celery",
            "-A",
            "app.ingestion.celery_app:celery_app",
            "worker",
            "--loglevel=INFO",
            "--concurrency=1",
            "--beat",
            "--schedule=/tmp/worksphere-celerybeat",
            "--queues=worksphere.phase7.parse",
            "--hostname=phase7@%h",
        ],
    )


if __name__ == "__main__":
    main()
