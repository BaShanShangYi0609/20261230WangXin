"""SQLite 连接管理。引擎延迟创建，测试里改 settings.data_dir 后调 reset_engine() 即可。"""
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


_engine = None
_session_factory = None


def _ensure_engine():
    global _engine, _session_factory
    if _engine is None:
        db_path = Path(settings.data_dir) / "app.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        _engine = create_engine(
            f"sqlite:///{db_path.as_posix()}",
            connect_args={"check_same_thread": False},
            future=True,
        )

        # SQLite 默认不校验外键，必须每条连接都打开，否则 ON DELETE CASCADE 不生效
        @event.listens_for(_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        _session_factory = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_session_factory():
    _ensure_engine()
    return _session_factory


def init_db() -> None:
    from . import models  # noqa: F401  确保所有表已注册到 Base.metadata

    engine = _ensure_engine()
    Base.metadata.create_all(engine)
    # create_all 不会给已有 SQLite 表加列。导出记录新增的来源关联列在这里做轻量迁移；
    # 新库由 create_all 直接建好，重复启动不会重复 ALTER。
    export_columns = {col["name"] for col in inspect(engine).get_columns("exports")}
    with engine.begin() as conn:
        if "doc_id" not in export_columns:
            conn.execute(text("ALTER TABLE exports ADD COLUMN doc_id INTEGER"))
        if "tree_id" not in export_columns:
            conn.execute(text("ALTER TABLE exports ADD COLUMN tree_id INTEGER"))
        note_columns = {col["name"] for col in inspect(engine).get_columns("notes")}
        if "target_type" not in note_columns:
            conn.execute(text("ALTER TABLE notes ADD COLUMN target_type VARCHAR(16) NOT NULL DEFAULT 'document'"))
        if "target_id" not in note_columns:
            conn.execute(text("ALTER TABLE notes ADD COLUMN target_id INTEGER"))
        if "section_key" not in note_columns:
            conn.execute(text("ALTER TABLE notes ADD COLUMN section_key TEXT NOT NULL DEFAULT ''"))
        if "section_title" not in note_columns:
            conn.execute(text("ALTER TABLE notes ADD COLUMN section_title TEXT NOT NULL DEFAULT ''"))
        # 旧笔记全部是原文笔记：补上目标 id，方便前端按模块精确查询。
        conn.execute(text("UPDATE notes SET target_id = doc_id WHERE target_type = 'document' AND target_id IS NULL"))
        diagram_columns = {col["name"] for col in inspect(engine).get_columns("diagrams")}
        if "doc_id" not in diagram_columns:
            conn.execute(text("ALTER TABLE diagrams ADD COLUMN doc_id INTEGER"))
        if "name" not in diagram_columns:
            conn.execute(text("ALTER TABLE diagrams ADD COLUMN name TEXT NOT NULL DEFAULT ''"))
        if "sort_order" not in diagram_columns:
            conn.execute(text("ALTER TABLE diagrams ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0"))
            # 旧数据的默认显示顺序按 id 从小到大，迁移后保持不变。
            conn.execute(text("UPDATE diagrams SET sort_order = id"))
        # 旧流程图没有直接的文档归属：从节点或教材反推，之后即可按资料列出全部图。
        conn.execute(text(
            "UPDATE diagrams SET doc_id = COALESCE("
            "(SELECT doc_id FROM nodes WHERE nodes.id = diagrams.node_id),"
            "(SELECT doc_id FROM textbooks WHERE textbooks.id = diagrams.textbook_id)"
            ") WHERE doc_id IS NULL"
        ))


def reset_engine() -> None:
    """测试用：释放当前连接池，下次访问按新的 DATA_DIR 重新建。"""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


def get_db():
    session_cls = get_session_factory()
    db = session_cls()
    try:
        yield db
    finally:
        db.close()
