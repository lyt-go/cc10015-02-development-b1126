"""样品登记领域服务：样品全生命周期管理，接受采样、拖网、沉积物等模块自动登记。

本服务同时承载"样品来源清单"和"重复登记归并"两条关键链路：
- 实验员凭样品编号查询时，同号样品必须按采集站位和采集记录逐条列明，
  水样与拖网登记的同号样品视为不同实物，不能互相替代。
- 库管归并重复登记时，只有同号、同站位、同类型且佐证齐全的记录才能合并；
  已批准的历史申请保留归并前冻结快照，未批准申请的引用自动延续到合并项。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 账面已确认（实物已到库、可用于批准分析）的登记状态。
CONFIRMED_STATUSES = ("已入库", "已移交")

# 登记来源到可读来源类型的映射。
SOURCE_LABELS: dict[str, str] = {
    "sampling_record": "水样采样",
    "bio_trawl": "拖网登记",
    "sediment_sample": "沉积物采样",
}


class SampleRegistryService(BaseModuleService):
    MODULE = "sample_registry"
    ENTITY = "样品登记簿"
    OPERATION_TERM = "确认登记"
    LIST_FIELDS = ["样品编号", "样品类型", "采集站位", "保存方式", "存放位置", "登记人", "登记日期", "备注说明"]
    REQUIRED_FIELDS = ["样品编号", "样品类型", "采集站位"]
    STATUS_ORDER = ["待登记", "已登记", "已入库", "已移交", "已归并"]
    ACTION_RULES = {"确认登记": "已登记", "执行入库": "已入库", "移交样品": "已移交", "归并登记": "已归并"}
    NEGATIVE_ACTIONS = []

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

        if entry.get("status") == "已归并":
            return None, f"登记记录 {entry_id} 已归并到记录 {entry.get('归并到')}，不能再执行状态动作"

        old_status = entry.get("status")
        entry["status"] = target
        entry["pending"] = target in ("待登记", "已登记")
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS

        store.mark_idempotent(idempotent_key)

        return entry, f"{self.ENTITY}已{action}"

    # ------------------------------------------------------------------
    # 样品来源清单
    # ------------------------------------------------------------------
    def source_type_of(self, row: dict[str, Any]) -> str:
        """判定一条登记记录的来源类型（水样采样/拖网登记/…）。"""
        synced = row.get("synced_from")
        if synced in SOURCE_LABELS:
            return SOURCE_LABELS[synced]
        sample_type = str(row.get("样品类型", ""))
        if "生物" in sample_type:
            return "拖网登记"
        return "水样采样"

    def list_sources(self, sample_no: str) -> list[dict[str, Any]]:
        """返回同号样品的来源清单：按采集站位和采集记录定位每一份实物。

        清单中的每条记录都带账面确认状态和归并去向，
        供实验员选样、库管审批和反查样品出处使用。
        """
        rows = store.find_by(self.MODULE, "样品编号", sample_no)
        result: list[dict[str, Any]] = []
        for row in rows:
            item = {
                "registry_id": row["id"],
                "样品编号": row.get("样品编号", ""),
                "样品类型": row.get("样品类型", ""),
                "采集站位": row.get("采集站位", ""),
                "来源类型": self.source_type_of(row),
                "来源记录号": row.get("来源记录号", ""),
                "synced_from": row.get("synced_from", ""),
                "登记日期": row.get("登记日期", ""),
                "登记人": row.get("登记人", ""),
                "status": row.get("status", ""),
                "账面已确认": row.get("status") in CONFIRMED_STATUSES,
                "存放位置": row.get("存放位置", ""),
                "保存方式": row.get("保存方式", ""),
                "备注说明": row.get("备注说明", ""),
                "归并到": row.get("归并到"),
            }
            result.append(item)
        return result

    def resolve_record(self, registry_id: int) -> dict[str, Any] | None:
        """沿归并链条解析一条登记记录当前实际指向的有效（合并项）记录。"""
        seen: set[int] = set()
        current_id = registry_id
        while current_id and current_id not in seen:
            seen.add(current_id)
            row = store.find(self.MODULE, current_id)
            if row is None:
                return None
            if row.get("status") != "已归并":
                return row
            current_id = row.get("归并到")
        return None

    def is_checked_in(self, registry_id: int) -> bool:
        """该登记记录（或其归并后的合并项）是否账面已确认。"""
        row = self.resolve_record(registry_id)
        return bool(row and row.get("status") in CONFIRMED_STATUSES)

    def is_sample_checked_in(self, sample_no: str) -> bool:
        """检查样品编号下是否存在已入库记录（兼容旧调用）。"""
        existing = store.find_one_by(self.MODULE, "样品编号", sample_no)
        if existing and existing.get("status") in CONFIRMED_STATUSES:
            return True
        return False

    def get_samples_by_station(self, station: str) -> list[dict[str, Any]]:
        """获取某站位下的所有样品。"""
        return store.find_by(self.MODULE, "采集站位", station)

    # ------------------------------------------------------------------
    # 重复登记归并
    # ------------------------------------------------------------------
    def merge_duplicate(
        self, survivor_id: int, duplicate_id: int, evidence: str
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any]]:
        """把同一水样的重复登记归并到保留的合并项。

        只有"同号 + 同采集站位 + 同样品类型 + 佐证齐全"的两条记录才允许归并；
        无法证明是同一份实物时拒绝，两份记录不能互相替代。

        返回 (合并项记录, 回执消息, 回执详情)，详情包含引用延续结果，
        供分析申请回执说明选中的原记录是否成功延续到合并项。
        """
        detail: dict[str, Any] = {}
        if survivor_id == duplicate_id:
            return None, "归并的两条登记记录不能是同一条记录", detail

        survivor = store.find(self.MODULE, survivor_id)
        duplicate = store.find(self.MODULE, duplicate_id)
        if survivor is None or duplicate is None:
            return None, "归并失败：指定的登记记录不存在或已归档", detail

        if survivor.get("status") == "已归并" or duplicate.get("status") == "已归并":
            return None, "归并失败：已归并的记录不能再次参与归并", detail

        # 实物同一性判定：同号、同站位、同类型，三者缺一不可。
        mismatch: list[str] = []
        if survivor.get("样品编号") != duplicate.get("样品编号"):
            mismatch.append("样品编号")
        if survivor.get("采集站位") != duplicate.get("采集站位"):
            mismatch.append("采集站位")
        if survivor.get("样品类型") != duplicate.get("样品类型"):
            mismatch.append("样品类型")
        if mismatch:
            return None, (
                f"归并拒绝：两条记录的{'、'.join(mismatch)}不一致，"
                "无法证明是同一份实物，两份记录不能互相替代"
            ), detail

        # 佐证要求：必须给出同一实物的判定依据。
        if not str(evidence or "").strip():
            return None, "归并拒绝：缺少同一实物佐证（采集站位与采集记录对应关系未说明），账面未确认", detail

        # 执行归并：重复登记标记为已归并并指向合并项。
        duplicate["status"] = "已归并"
        duplicate["pending"] = False
        duplicate["归并到"] = survivor_id
        duplicate["归并佐证"] = evidence.strip()
        store.mark_idempotent(f"{self.MODULE}:{duplicate_id}:归并登记")

        merged_from = list(survivor.get("归并来源", []))
        merged_from.append(duplicate_id)
        survivor["归并来源"] = merged_from

        # 处理分析申请的引用延续：未批准申请自动改引合并项；已批准申请保留冻结快照。
        continuations = self._continue_request_references(duplicate_id, survivor_id)
        detail["survivor_id"] = survivor_id
        detail["duplicate_id"] = duplicate_id
        detail["样品编号"] = survivor.get("样品编号")
        detail["延续结果"] = continuations
        continued = [c for c in continuations if c["处理"] == "已延续到合并项"]
        frozen = [c for c in continuations if c["处理"] == "保留归并前来源快照"]
        message = (
            f"重复登记 {duplicate_id} 已归并到合并项 {survivor_id}"
            f"（样品 {survivor.get('样品编号')} / 站位 {survivor.get('采集站位')}）"
        )
        if continued:
            message += "；未批准申请的选样引用已延续到合并项"
        if frozen:
            message += "；已批准历史申请保留归并前来源快照"
        detail["message"] = message
        return survivor, message, detail

    def _continue_request_references(self, duplicate_id: int, survivor_id: int) -> list[dict[str, Any]]:
        """把引用被归并记录的分析申请分流处理。"""
        results: list[dict[str, Any]] = []
        for req in store.rows("analysis_request"):
            if req.get("样品来源登记id") != duplicate_id:
                continue
            if req.get("status") == "已批准":
                # 历史批准项：冻结快照不动，仍可查到归并之前引用的样品来源。
                req.setdefault("来源归并留痕", []).append({
                    "原登记记录": duplicate_id,
                    "合并项": survivor_id,
                    "处理": "快照已冻结，保留归并前来源",
                })
                results.append({
                    "request_id": req["id"],
                    "处理": "保留归并前来源快照",
                })
            else:
                # 未批准申请：引用自动延续到合并项，实验员随后仍可取样。
                req["样品来源登记id"] = survivor_id
                req.setdefault("来源归并留痕", []).append({
                    "原登记记录": duplicate_id,
                    "合并项": survivor_id,
                    "处理": "引用自动延续到合并项",
                })
                results.append({
                    "request_id": req["id"],
                    "处理": "已延续到合并项",
                    "合并项": survivor_id,
                })
        return results
