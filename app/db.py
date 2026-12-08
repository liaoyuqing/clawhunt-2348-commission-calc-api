"""数据库连接与只读会话。

试算接口的全部查询都走 read_only_session()：事务开启后第一条语句就是
"SET TRANSACTION READ ONLY"，PostgreSQL 会在服务端拒绝任何写入，
因此「试算不写库」由数据库保证，而不是靠代码自觉。
"""
from __future__ import annotations

import contextlib
from typing import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker


class Database:
    """引擎 + 会话工厂。"""

    def __init__(self, url: str) -> None:
        self.engine = create_engine(url, pool_pre_ping=True, future=True)
        self.session_factory = sessionmaker(
            bind=self.engine, expire_on_commit=False, future=True
        )

    @contextlib.contextmanager
    def read_only_session(self) -> Iterator[Session]:
        """开启一个 PostgreSQL READ ONLY 事务并产出会话。"""
        with self.engine.connect() as conn:
            with conn.begin():
                conn.execute(text("SET TRANSACTION READ ONLY"))
                session = Session(bind=conn, expire_on_commit=False)
                try:
                    yield session
                finally:
                    session.close()

    def dispose(self) -> None:
        self.engine.dispose()
