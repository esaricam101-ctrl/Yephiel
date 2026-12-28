from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

_url = settings.database_url
if _url.startswith("postgresql://"):
    _url = _url.replace("postgresql://", "postgresql+psycopg://", 1)

engine = create_engine(
    _url,
    pool_pre_ping=True,
    connect_args={"check_same_thread": False} if _url.startswith("sqlite") else {},
)


if _url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(conn, _record):
        """API istekleri ile arka plan işçileri aynı dosyaya yazar: okuyan yazanı beklemesin, yazan sıra beklesin."""
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def create_schema() -> None:
    """Tabloları kurar; eski bir veritabanında sonradan eklenen sütunları tamamlar."""
    Base.metadata.create_all(engine)
    if "sponsor" not in {c["name"] for c in inspect(engine).get_columns("content_jobs")}:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE content_jobs ADD COLUMN sponsor VARCHAR(120) NOT NULL DEFAULT ''"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
