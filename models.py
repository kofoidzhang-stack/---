"""SQLAlchemy 数据库模型"""
import uuid
from datetime import datetime, date
from sqlalchemy import Column, String, Text, Date, DateTime, func
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class FortuneRecord(Base):
    __tablename__ = "fortune_records"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at = Column(DateTime, default=func.now(), nullable=False)

    gender = Column(String(4), nullable=False)            # 男/女
    birth_date = Column(Date, nullable=False)              # 公历出生日期
    birth_time = Column(String(5), nullable=False)         # HH:MM
    birth_hour_cn = Column(String(4), nullable=False)      # 十二时辰
    birthplace = Column(String(100), nullable=False)       # 出生地
    focus_area = Column(String(20), default="综合")        # 关注领域

    result = Column(Text, nullable=True)                   # 算命结果 Markdown
