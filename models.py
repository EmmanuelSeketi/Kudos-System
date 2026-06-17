from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, Enum
from sqlalchemy.orm import declarative_base, relationship
import enum

Base = declarative_base()


class KudosCategory(str, enum.Enum):
    teamwork = "teamwork"
    innovation = "innovation"
    leadership = "leadership"
    helpfulness = "helpfulness"
    other = "other"


class User(Base):
    __tablename__ = 'users'

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, nullable=False)
    is_admin = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    kudos_sent = relationship(
        'Kudos',
        foreign_keys='Kudos.sender_id',
        back_populates='sender',
        lazy='dynamic',
    )
    kudos_received = relationship(
        'Kudos',
        foreign_keys='Kudos.recipient_id',
        back_populates='recipient',
        lazy='dynamic',
    )

    def to_dict(self):
        return {"id": self.id, "name": self.name}


class Kudos(Base):
    __tablename__ = 'kudos'

    id = Column(Integer, primary_key=True)
    sender_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    recipient_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    message = Column(String(280), nullable=False)
    category = Column(Enum(KudosCategory), nullable=False, default=KudosCategory.other)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    is_visible = Column(Boolean, default=True, nullable=False)
    hidden_by = Column(Integer, ForeignKey('users.id'), nullable=True)
    hidden_at = Column(DateTime, nullable=True)

    sender = relationship('User', foreign_keys=[sender_id], back_populates='kudos_sent')
    recipient = relationship('User', foreign_keys=[recipient_id], back_populates='kudos_received')

    def to_dict(self):
        return {
            "id": self.id,
            "sender": self.sender.to_dict() if self.sender else None,
            "recipient": self.recipient.to_dict() if self.recipient else None,
            "message": self.message,
            "category": self.category.value if self.category else None,
            "created_at": self.created_at.isoformat() + "Z" if self.created_at else None,
        }