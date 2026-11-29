# app/core/database.py

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from app.core.config import settings

class Base(declarative_base):
    pass

engine = create_engine(url = settings.DATABASE_URL,pool_pre_ping = True)
SessionLocal = sessionmaker(bind = engine, autoflush = False)

def get_db():
    db = SessionLocal()
    try:
        yield db

    finally:
        db.close()