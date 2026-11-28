"""分析申请领域服务。

批准分析必须绑定样品来源清单中选中的"具体登记记录"，而不能只凭样品编号：
- 同号样品可能来自不同采集站位（如水样 W7 与拖网登记 W7），审批依据样品归属判定；
- 选中水样后申请不可自动改引拖网样品，登记记录与申请样品编号不一致直接拒绝；
- 只登记未入库的样品可以查到出处，但账面未确认，不能用来批准分析；
- 批准时冻结来源快照，库管可从批准结果反查到那一份样品；
- 已批准的历史申请保留归并之前引用的样品来源。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.sample_registry import CONFIRMED_STATUSES, SampleRegistryService
from app.store import store


class AnalysisRequestService(BaseModuleService):
    MODULE = "analysis_request"
    ENTITY = "分析申请单"
    OPERATION_TERM = "提交申请"
    LIST_FIELDS = ["申请样品", "分析项目", "分析方法", "预期周期", "申请人", "审批人", "申请日期", "备注说明"]
    REQUIRED_FIELDS = ["申请样品", "分析项目", "分析方法"]
    STATUS_ORDER = ["草稿", "已提交", "已批准", "已驳回", "已取样"]
    ACTION_RULES = {"提交申请": "已提交", "批准分析": "已批准", "驳回申请": "已驳回", "凭证取样": "已取样"}
    NEGATIVE_ACTIONS = ["驳回申请"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """登记申请时可同时选定样品来源清单中的一条登记记录。"""
        entry, missing = super().create_entry(values)
        if entry is None:
            return entry, missing
        registry_id = values.get("样品来源登记id")
        if registry_id not in (None, ""):
            bound, msg = self._bind_source(entry, int(registry_id))
            if bound is None:
                # 选样证据无效时直接给出账面未确认/归属不符的拒绝结果，不落无效绑定。
                return None, [msg]
        return entry, []

    def select_source(self, entry_id: int, registry_id: int) -> tuple[dict[str, Any] | None, str]:
        """实验员持样品来源清单，选定一条具体登记记录作为本申请的样品来源。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        bound, msg = self._bind_source(entry, registry_id)
        if bound is None:
            return None, msg
        return entry, f"已选定样品来源：登记记录 {registry_id}（{msg}）"

    def _bind_source(self, entry: dict[str, Any], registry_id: int) -> tuple[dict[str, Any] | None, str]:
        """校验并绑定样品来源登记记录，返回 (登记记录, 说明) 或 (None, 拒绝原因)。"""
        registry = store.find("sample_registry", registry_id)
        if registry is None:
            return None, f"选样拒绝：登记记录 {registry_id} 不存在，样品出处无法确认"

        # 归属判定：登记记录的样品编号必须与申请样品一致，杜绝同号跨来源自动改引。
        if str(registry.get("样品编号", "")) != str(entry.get("申请样品", "")):
            return None, (
                f"选样拒绝：登记记录 {registry_id} 的样品编号为「{registry.get('样品编号')}」"
                f"（{registry.get('采集站位')}），与申请样品「{entry.get('申请样品')}」归属不一致，"
                "不能互相替代，申请不会自动改引其他同号样品"
            )

        # 账面确认：只登记未入库的样品可查出处，但不能用于选样批准链路。
        if registry.get("status") not in CONFIRMED_STATUSES:
            return None, (
                f"选样拒绝：登记记录 {registry_id}（{registry.get('样品编号')}/"
                f"{registry.get('采集站位')}）当前状态为「{registry.get('status')}」，"
                "账面未确认，仅可查询出处，不能用于批准分析"
            )

        entry["样品来源登记id"] = registry_id
        entry["样品来源归属"] = {
            "registry_id": registry_id,
            "采集站位": registry.get("采集站位", ""),
            "来源记录号": registry.get("来源记录号", ""),
            "来源类型": SampleRegistryService().source_type_of(registry),
        }
        return registry, f"{registry.get('采集站位')} / {registry.get('来源记录号', '')}"

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        # 幂等检查
        idempotent_key = f"{self.MODULE}:{entry_id}:{action}"
        if store.is_idempotent(idempotent_key):
            return None, f"动作「{action}」已执行，请勿重复操作"

        # 凭证取样：只有已批准申请才能取样，返回合并项记录的实际取样位置。
        if action == "凭证取样":
            if entry.get("status") != "已批准":
                return None, f"凭证取样拒绝：申请当前状态为「{entry.get('status')}」，需先经批准分析"
            location = self._sampling_location(entry)
            if location is None:
                return None, "凭证取样拒绝：未绑定有效的样品来源记录，无法确定取样位置"
            entry["status"] = target
            entry["pending"] = False
            entry["取样位置"] = location
            store.mark_idempotent(idempotent_key)
            return entry, f"凭证取样成功，请到「{location}」取样"

        # 批准分析前：按样品来源清单选中的实际登记记录做归属与账面确认校验。
        if action == "批准分析":
            error = self._validate_for_approval(entry)
            if error:
                return None, error

        entry["status"] = target
        entry["pending"] = target in ("草稿", "已提交")
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS

        if action == "批准分析":
            self._freeze_source_snapshot(entry)

        store.mark_idempotent(idempotent_key)
        return entry, f"{self.ENTITY}已{action}"

    def _validate_for_approval(self, entry: dict[str, Any]) -> str | None:
        """批准分析的完整校验，返回拒绝原因；通过返回 None。"""
        registry_id = entry.get("样品来源登记id")
        sample_name = entry.get("申请样品", "")

        if not registry_id:
            # 兼容旧链路：未显式选定来源时按样品编号回查，存在但未入库同样拒绝。
            registry_rows = store.find_by("sample_registry", "样品编号", sample_name)
            if registry_rows:
                sample = registry_rows[0]
                if sample.get("status") not in CONFIRMED_STATUSES:
                    return (
                        f"样品「{sample_name}」尚未入库，账面未确认"
                        f"（当前状态：{sample.get('status', '未知')}），不能批准分析申请"
                    )
            return None

        registry = store.find("sample_registry", registry_id)
        if registry is None:
            return f"批准拒绝：绑定的登记记录 {registry_id} 不存在，样品出处无法确认"

        # 归属判定：不允许同号跨来源替代。
        if str(registry.get("样品编号", "")) != str(sample_name):
            return (
                f"批准拒绝：登记记录 {registry_id} 归属「{registry.get('样品编号')}」"
                f"（{registry.get('采集站位')}），与申请样品「{sample_name}」不是同一份实物"
            )

        # 账面确认校验（沿归并链条解析到当前合并项）。
        registry_svc = SampleRegistryService()
        effective = registry_svc.resolve_record(int(registry_id))
        if effective is None:
            return f"批准拒绝：登记记录 {registry_id} 的归并链条无法解析，样品出处不可追溯"
        if effective.get("status") not in CONFIRMED_STATUSES:
            return (
                f"批准拒绝：样品「{sample_name}」登记记录 {registry_id}"
                f"（{effective.get('采集站位')}）账面未确认，当前状态「{effective.get('status')}」，"
                "只登记未入库的样品不能用来批准分析"
            )
        return None

    def _freeze_source_snapshot(self, entry: dict[str, Any]) -> None:
        """批准时冻结来源快照，库管可从批准结果反查到那一份样品。"""
        registry_id = entry.get("样品来源登记id")
        if not registry_id:
            return
        registry_svc = SampleRegistryService()
        # 冻结的是申请当时选中的原始登记记录内容（归并前来源可永久追溯）。
        original = store.find("sample_registry", int(registry_id))
        effective = registry_svc.resolve_record(int(registry_id))
        if original is None:
            return
        entry["样品来源快照"] = {
            "registry_id": original["id"],
            "样品编号": original.get("样品编号", ""),
            "样品类型": original.get("样品类型", ""),
            "采集站位": original.get("采集站位", ""),
            "来源类型": registry_svc.source_type_of(original),
            "来源记录号": original.get("来源记录号", ""),
            "存放位置": original.get("存放位置", ""),
            "登记日期": original.get("登记日期", ""),
            "冻结时状态": original.get("status", ""),
            "当前合并项": effective["id"] if effective else None,
        }
        entry["批准反查登记id"] = effective["id"] if effective else original["id"]

    def _sampling_location(self, entry: dict[str, Any]) -> str | None:
        """取样位置以归并后合并项的实际存放位置为准。"""
        registry_id = entry.get("样品来源登记id")
        if not registry_id:
            return None
        effective = SampleRegistryService().resolve_record(int(registry_id))
        if effective is None:
            return None
        return str(effective.get("存放位置", "")) or None

    def source_detail(self, entry_id: int) -> dict[str, Any] | None:
        """返回申请的样品来源详情：历史冻结快照 + 当前解析到的合并项。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        registry_id = entry.get("样品来源登记id")
        if not registry_id:
            return {
                "request_id": entry_id,
                "申请样品": entry.get("申请样品", ""),
                "has_binding": False,
            }
        registry_svc = SampleRegistryService()
        original = store.find("sample_registry", int(registry_id))
        effective = registry_svc.resolve_record(int(registry_id))
        return {
            "request_id": entry_id,
            "申请样品": entry.get("申请样品", ""),
            "has_binding": True,
            "选中登记记录id": registry_id,
            "冻结快照": entry.get("样品来源快照"),
            "原始登记记录": {
                "registry_id": original["id"],
                "采集站位": original.get("采集站位", ""),
                "来源记录号": original.get("来源记录号", ""),
                "来源类型": registry_svc.source_type_of(original),
                "status": original.get("status", ""),
                "存放位置": original.get("存放位置", ""),
                "归并到": original.get("归并到"),
            } if original else None,
            "当前取样记录": {
                "registry_id": effective["id"],
                "采集站位": effective.get("采集站位", ""),
                "来源记录号": effective.get("来源记录号", ""),
                "status": effective.get("status", ""),
                "存放位置": effective.get("存放位置", ""),
            } if effective else None,
            "来源归并留痕": entry.get("来源归并留痕", []),
        }
