from datetime import date
from enum import Enum

from pydantic import BaseModel, Field


class RebalanceFrequency(str, Enum):
    WEEKLY = "weekly"
    MONTHLY = "monthly"


class BacktestRequest(BaseModel):
    start_date: date
    end_date: date
    frequency: RebalanceFrequency = RebalanceFrequency.MONTHLY
    top_n: int = Field(default=30, ge=1, le=100)


class SnapshotPreviewRequest(BaseModel):
    signal_date: date


class HistoricalValuationSyncRequest(BaseModel):
    start_date: date
    end_date: date


class HistoricalQuoteSyncRequest(BaseModel):
    start_date: date
    end_date: date
