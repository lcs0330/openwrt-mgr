"""Pydantic request/response models."""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class DeviceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    host: str = Field(..., min_length=1, max_length=255)
    port: int = Field(80, ge=1, le=65535)
    username: str = Field("root", min_length=1)
    password: str = ""
    ssh_port: int = Field(22, ge=1, le=65535)
    use_https: bool = False


class DeviceUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=64)
    host: Optional[str] = Field(None, min_length=1, max_length=255)
    port: Optional[int] = Field(None, ge=1, le=65535)
    username: Optional[str] = Field(None, min_length=1)
    password: Optional[str] = None
    ssh_port: Optional[int] = Field(None, ge=1, le=65535)
    use_https: Optional[bool] = None


class DeviceOut(BaseModel):
    id: int
    name: str
    host: str
    port: int
    username: str
    ssh_port: int
    use_https: bool
    has_password: bool
    created_at: Optional[str] = None


class BatchRequest(BaseModel):
    ids: List[int] = Field(..., min_length=1)
    action: str = Field(..., pattern="^(reboot|restart_network|wifi_on|wifi_off)$")


class TerminalStart(BaseModel):
    id: int
    cols: int = 80
    rows: int = 24


class ApiResponse(BaseModel):
    ok: bool = True
    data: Optional[Any] = None
    error: Optional[str] = None
