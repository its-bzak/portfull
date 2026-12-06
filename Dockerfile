# The Portfull web app as it runs on Azure Container Apps (docs/deploy.md).
# Local development doesn't need this image: `python app/app.py` is enough.
#
#   docker build -t portfull .
#   docker run --rm -p 127.0.0.1:8000:8000 portfull       then open http://127.0.0.1:8000
#
# Configuration comes only from environment variables (Container Apps
# secrets in production); no .env file is in the image.

# Debian 13 (trixie): Microsoft's ODBC driver supports it, and pyodbc needs
# that driver to reach SQL Server. Same Python version as the dev .venv.
FROM python:3.14-slim-trixie

# Links the image to the repository on the GitHub Container Registry.
LABEL org.opencontainers.image.source="https://github.com/its-bzak/portfull"

# Microsoft's Debian steps for ODBC Driver 18. The driver links
# libgssapi_krb5.so.2 without declaring it, so that package is listed too.
# ca-certificates stays: the driver verifies Azure SQL's certificate with it.
# curl is only needed to fetch Microsoft's repository package.
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl; \
    debian_version="$(. /etc/os-release && echo "${VERSION_ID%%.*}")"; \
    curl -fsSLO "https://packages.microsoft.com/config/debian/${debian_version}/packages-microsoft-prod.deb"; \
    dpkg -i packages-microsoft-prod.deb; \
    rm packages-microsoft-prod.deb; \
    apt-get update; \
    ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18 libgssapi-krb5-2; \
    apt-get purge -y --auto-remove curl; \
    rm -rf /var/lib/apt/lists/*

# Logs reach the Container Apps log stream as they're written.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/portfull

# Dependencies first, so a code change doesn't reinstall them.
COPY app/requirements.txt app/requirements.txt
RUN pip install --no-cache-dir --root-user-action=ignore -r app/requirements.txt

# Only the app and the frontend. Migrations run from the developer's machine
# (docs/deploy.md), and .dockerignore keeps everything else out.
COPY app/ app/
COPY web/ web/

# An unprivileged user: a compromised app can't change the image's files.
RUN useradd --no-create-home --shell /usr/sbin/nologin --uid 10001 portfull
USER portfull

# Container Apps' ingress sends traffic here (its target port).
EXPOSE 8000

# One worker: Flask-SocketIO can't share connections across workers, so it
# needs a single process; threads serve concurrent requests. Each open
# WebSocket (a status page receiving live updates) holds a thread for as
# long as the page is open, so 100 threads allow about 95 open pages, the
# value Flask-SocketIO's docs use.
# On a stop or deploy, gunicorn waits up to --graceful-timeout for requests
# to finish, and an open WebSocket never does. Until then, open pages stay
# on the old replica, which no longer gets webhooks, so they miss updates;
# once it exits they reconnect and reload. 10 s (GitHub's webhook timeout,
# far longer than any request here) keeps that short, and gunicorn exits
# before Container Apps' 30-second grace period ends in a kill.
# --chdir puts app/ on sys.path, where app.py imports its sibling modules.
# No control socket: nothing here uses it, and the user has no home to put
# it in.
CMD ["gunicorn", "--chdir", "app", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "100", "--graceful-timeout", "10", "--no-control-socket", "--access-logfile", "-", "app:app"]
