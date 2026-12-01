# scripts/create_tables.py

from app.core.database import Base, engine
from app import models

Base.metadata.create_all(bind=engine)