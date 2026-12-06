# The Portfull web app as it runs on Azure App Service (see agent_plan.md;
# docs/deploy.md once written). Local development doesn't need this image:
# `flask run` is enough.
#
#   docker build -t portfull .
#   docker run --rm -p 127.0.0.1:8000:8000 portfull       then open http://127.0.0.1:8000
#
# Configuration comes only from environment variables (App Service app
# settings); no .env file is in the image.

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

# Logs reach App Service's log stream as they're written.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/portfull

# Dependencies first, so a code change doesn't reinstall them.
COPY app/requirements.txt app/requirements.txt
RUN pip install --no-cache-dir --root-user-action=ignore -r app/requirements.txt

# Only the app and the frontend. Migrations run from the developer's machine
# (agent_plan.md, decision 4), and .dockerignore keeps everything else out.
COPY app/ app/
COPY web/ web/

# An unprivileged user: a compromised app can't change the image's files.
RUN useradd --no-create-home --shell /usr/sbin/nologin --uid 10001 portfull
USER portfull

# App Service sends traffic to the port in its WEBSITES_PORT setting.
EXPOSE 8000

# One worker: Flask-SocketIO can't share connections across workers, so it
# needs a single process; threads serve concurrent requests. --chdir puts
# app/ on sys.path, where app.py imports its sibling modules. No control
# socket: nothing here uses it, and the user has no home to put it in.
CMD ["gunicorn", "--chdir", "app", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "16", "--no-control-socket", "--access-logfile", "-", "app:app"]
