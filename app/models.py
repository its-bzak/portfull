"""SQLAlchemy models for Portfull (schema v1).

Two kinds of data live here, in separate tables on purpose:

- GitHub activity: connected repositories, the activity they produce (already
  translated into plain English) and the webhook deliveries received.
- Client communication written by the developer: milestones, progress notes
  and next steps.

Every schema change goes through an Alembic migration in migrations/.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Dialect,
    Enum,
    ForeignKey,
    Index,
    MetaData,
    TypeDecorator,
    Unicode,
    UniqueConstraint,
    Uuid,
    false,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Allowed values for the coded columns. web/render.js maps the same values to
# labels and icons, so a new value belongs in both places.
PROJECT_STATUSES = ("on_track", "needs_attention", "paused")
CHECKS_STATES = ("passing", "failing", "pending")
MILESTONE_STATES = ("done", "in_progress", "upcoming")
ACTIVITY_KINDS = (
    "work_saved",  # push
    "review_started",  # pull request opened
    "feature_finished",  # pull request merged
    "item_added",  # issue opened
    "item_resolved",  # issue closed
    "checks_passed",  # CI succeeded
    "checks_failed",  # CI failed
)

# SQL Server gives unnamed constraints random names (PK__projects__3213E83F...),
# which would differ between databases and make later migrations that drop or
# alter them fragile. These patterns give every constraint and index a
# predictable name.
NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UtcDateTime(TypeDecorator[datetime]):
    """A DATETIMEOFFSET column that only ever holds UTC.

    Naive datetimes are rejected, because their time zone is unknown. Aware
    ones are converted to UTC: GitHub sends some timestamps, such as commit
    times, with the author's local offset. Values read back are aware UTC
    datetimes.
    """

    impl = DateTime
    cache_ok = True

    def __init__(self) -> None:
        super().__init__(timezone=True)

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError(
                "Timestamps must be timezone-aware, for example datetime.now(UTC); "
                "a naive datetime has no time zone to convert from."
            )
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        # Only UTC is ever stored, so a value without an offset is still UTC.
        if value.utcoffset() is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


def coded(name: str, values: tuple[str, ...]) -> Enum:
    """A short code column: VARCHAR plus a CHECK constraint listing the values.

    SQL Server has no enum type, hence native_enum=False. validate_strings
    rejects an unknown value in Python, before it reaches the database. The
    length leaves room for longer values. Autogenerate doesn't notice a
    changed value list, so adding a value needs a hand-written migration that
    replaces the CHECK constraint.
    """
    return Enum(
        *values,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        length=32,
    )


class Project(Base):
    """A client project and the status page that shows its progress."""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(Unicode(100), unique=True)
    name: Mapped[str] = mapped_column(Unicode(200))
    summary: Mapped[str | None] = mapped_column(Unicode(500))
    # Set manually by the developer, not worked out from activity.
    status: Mapped[str] = mapped_column(coded("status", PROJECT_STATUSES))
    # A public demo where anyone can add activity by opening an issue
    # (docs/playground.md). Its page shows only recent activity and links to
    # its repository. The server default keeps inserts that don't name the
    # column working, such as those from code deployed before it existed.
    is_playground: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), server_default=func.sysutcdatetime())

    # passive_deletes: the database's ON DELETE CASCADE removes the children,
    # so the ORM doesn't load them just to delete them.
    repositories: Mapped[list["Repository"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    milestones: Mapped[list["Milestone"]] = relationship(
        back_populates="project",
        order_by="Milestone.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    progress_notes: Mapped[list["ProgressNote"]] = relationship(
        back_populates="project",
        order_by="ProgressNote.created_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    next_steps: Mapped[list["NextStep"]] = relationship(
        back_populates="project",
        order_by="NextStep.position",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Repository(Base):
    """A GitHub repository connected to a project, shown under a client-friendly name."""

    __tablename__ = "repositories"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    # GitHub's numeric ID stays the same when a repository is renamed or
    # transferred, so webhooks are matched on it rather than on full_name.
    github_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    full_name: Mapped[str] = mapped_column(Unicode(200))  # "owner/name"; changes on rename
    display_name: Mapped[str] = mapped_column(Unicode(100))  # what the client sees, e.g. "Website"
    # The latest CI result; None until the repository reports one.
    checks_state: Mapped[str | None] = mapped_column(coded("checks_state", CHECKS_STATES))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), server_default=func.sysutcdatetime())

    project: Mapped[Project] = relationship(back_populates="repositories")
    activity_events: Mapped[list["ActivityEvent"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan", passive_deletes=True
    )


class ActivityEvent(Base):
    """One piece of repository activity, already written in plain English for the client."""

    __tablename__ = "activity_events"
    __table_args__ = (
        # The same activity can arrive twice: from the backfill and a webhook,
        # or from a backfill run again. This makes the second copy a
        # constraint violation instead of a duplicate entry in the feed.
        UniqueConstraint("repository_id", "source_key"),
        # The feed lists a project's newest activity first.
        Index(None, "repository_id", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(coded("kind", ACTIVITY_KINDS))
    title: Mapped[str] = mapped_column(Unicode(500))
    occurred_at: Mapped[datetime] = mapped_column(UtcDateTime())  # when it happened on GitHub
    # Identifies the GitHub object and action the activity came from, such as
    # a pull request number plus "merged". The webhook handling defines the format.
    source_key: Mapped[str] = mapped_column(Unicode(200))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), server_default=func.sysutcdatetime())

    repository: Mapped[Repository] = relationship(back_populates="activity_events")


class WebhookDelivery(Base):
    """A webhook delivery already received, recorded so a redelivery is ignored."""

    __tablename__ = "webhook_deliveries"

    # The X-GitHub-Delivery GUID. It lives in its own table, rather than on
    # activity_events, because backfilled events have no delivery ID and SQL
    # Server allows only one NULL in a UNIQUE column.
    delivery_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    event: Mapped[str] = mapped_column(Unicode(100))  # X-GitHub-Event, e.g. "push"
    received_at: Mapped[datetime] = mapped_column(UtcDateTime(), server_default=func.sysutcdatetime())


class Milestone(Base):
    """A stage of the project, entered by the developer and shown as a checklist."""

    __tablename__ = "milestones"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]  # order on the page, lowest first
    title: Mapped[str] = mapped_column(Unicode(200))
    state: Mapped[str] = mapped_column(coded("state", MILESTONE_STATES))

    project: Mapped[Project] = relationship(back_populates="milestones")


class ProgressNote(Base):
    """A written update for the client; the status page lists the newest first.

    Most come from the developer's /update comments on GitHub (see
    github_events.py); the demo seeds write a few directly.
    """

    __tablename__ = "progress_notes"
    __table_args__ = (
        # A comment is one note: an edit updates it, and a replayed delivery
        # can't add it twice. Filtered, because SQL Server allows only one NULL
        # in a UNIQUE constraint, and notes not from GitHub have none.
        Index(
            None,
            "github_comment_id",
            unique=True,
            mssql_where=text("github_comment_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    # NVARCHAR(max). Not UnicodeText: without a live connection to check the
    # server version, SQLAlchemy compiles that to the deprecated NTEXT type.
    body: Mapped[str] = mapped_column(Unicode())
    author: Mapped[str] = mapped_column(Unicode(100))  # as the client sees it: a GitHub username, or "Portfull"
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), server_default=func.sysutcdatetime())
    # The GitHub comment the note came from; None for a note written directly.
    # Comment IDs are unique across GitHub, like repository IDs.
    github_comment_id: Mapped[int | None] = mapped_column(BigInteger)

    project: Mapped[Project] = relationship(back_populates="progress_notes")


class NextStep(Base):
    """Planned work, shown to the client as a to-do they can't tick."""

    __tablename__ = "next_steps"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]  # order on the page, lowest first
    title: Mapped[str] = mapped_column(Unicode(300))

    project: Mapped[Project] = relationship(back_populates="next_steps")
