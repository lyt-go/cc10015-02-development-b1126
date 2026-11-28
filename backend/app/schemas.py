"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    extra: dict[str, Any] | None = None
    detail: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class MergeSamplePayload(BaseModel):
    """归并同一水样的重复登记：survivor 为保留的合并项，duplicate 为被归并的重复登记。"""
    survivor_id: int
    duplicate_id: int
    evidence: str = ""


class SelectSourcePayload(BaseModel):
    """分析申请选定样品来源清单中的一条具体登记记录。"""
    registry_id: int
