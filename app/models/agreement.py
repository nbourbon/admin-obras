"""Project-scoped transfer aggregate. Amounts are integer minor units."""

from sqlalchemy import (
    Column,
    Integer,
    String,
    Date,
    ForeignKey,
    JSON,
    LargeBinary,
    event,
    DDL,
    UniqueConstraint,
)
from app.database import Base


class Agreement(Base):
    __tablename__ = "participation_agreements"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False, index=True)
    seller_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    author = Column(Integer, ForeignKey("users.id"), nullable=False)
    effective = Column(Date, nullable=False)
    status = Column(String(16), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    __mapper_args__ = {"version_id_col": version}
    data = Column(JSON, nullable=False)
    request_key = Column(String(80), nullable=False)
    __table_args__ = (UniqueConstraint("project_id", "request_key"),)


class Evidence(Base):
    __tablename__ = "agreement_evidence"
    id = Column(Integer, primary_key=True)
    agreement_id = Column(
        Integer, ForeignKey("participation_agreements.id"), nullable=False, index=True
    )
    content = Column(LargeBinary, nullable=False)
    extension = Column(String(4), nullable=False)


for table in (Agreement.__table__, Evidence.__table__):
    event.listen(
        table,
        "after_create",
        DDL("ALTER TABLE %(fullname)s ENABLE ROW LEVEL SECURITY").execute_if(
            dialect="postgresql"
        ),
    )
