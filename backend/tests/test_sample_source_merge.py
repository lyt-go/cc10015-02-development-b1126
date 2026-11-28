# -*- coding: utf-8 -*-
"""W7 同号样品来源清单、分析申请选样、重复登记归并的端到端业务测试。

剧本：
1. 同号 W7 分别来自 S02（水样）和 T04（拖网），来源清单分开列明；
2. 先选 S02 的登记记录发分析申请；
3. 库管归并一条 S02 的重复登记，回执说明引用延续；
4. 复查历史批准项及本次申请的取样位置；
5. 尝试用 T04 尚未入库的样品批准分析，应得到账面未确认的拒绝；
6. 无法证明同一实物的两条记录不能互相替代。
"""
from __future__ import annotations

import pytest

from app.services.analysis_request import AnalysisRequestService
from app.services.sample_registry import SampleRegistryService
from app.store import store


@pytest.fixture(autouse=True)
def reset_store():
    store.reset()


def _registry():
    return store.rows("sample_registry")


def _requests():
    return store.rows("analysis_request")


# ============================================================
# 1. 样品来源清单：同号 W7 按采集站位与采集记录区分
# ============================================================
def test_source_list_separates_same_number_samples():
    svc = SampleRegistryService()
    sources = svc.list_sources("W7")

    # W7 共三条登记：S02 水样两条 + T04 拖网一条
    assert len(sources) == 3
    stations = sorted(item["采集站位"] for item in sources)
    assert stations == ["S02", "S02", "T04"]

    water = [s for s in sources if s["来源类型"] == "水样采样"]
    trawl = [s for s in sources if s["来源类型"] == "拖网登记"]
    assert len(water) == 2 and len(trawl) == 1

    # 每条都能用采集站位 + 采集记录号定位
    trawl_item = trawl[0]
    assert trawl_item["采集站位"] == "T04"
    assert trawl_item["来源记录号"] == "BT-W7-01"
    assert trawl_item["账面已确认"] is False  # 只登记未入库

    # S02 两条水样均已入库，账面确认
    assert all(s["账面已确认"] for s in water)


def test_source_list_unknown_sample_returns_empty():
    svc = SampleRegistryService()
    assert svc.list_sources("NOT-EXIST") == []


# ============================================================
# 2. 选 S02 水样发申请：绑定具体登记记录，不能自动改引拖网样品
# ============================================================
def test_select_s02_water_sample_and_submit_request():
    analysis_svc = AnalysisRequestService()

    # 新建分析申请并直接选定 S02 入库水样（登记记录 id=4）
    entry, missing = analysis_svc.create_entry({
        "申请样品": "W7",
        "分析项目": "溶解氧测定",
        "分析方法": "碘量法",
        "样品来源登记id": 4,
    })
    assert entry is not None, f"选样建单应成功: {missing}"
    request_id = entry["id"]
    assert entry["样品来源登记id"] == 4
    assert entry["样品来源归属"]["采集站位"] == "S02"

    # 提交申请
    entry, msg = analysis_svc.run_action(request_id, "提交申请")
    assert entry is not None and entry["status"] == "已提交"

    # 批准：通过归属与账面确认校验，并冻结来源快照
    entry, msg = analysis_svc.run_action(request_id, "批准分析")
    assert entry is not None, f"S02 已入库水样应可批准: {msg}"
    assert entry["status"] == "已批准"
    snapshot = entry["样品来源快照"]
    assert snapshot["采集站位"] == "S02"
    assert snapshot["来源记录号"] == "SR-W7-01"
    # 库管可从批准结果反查到那一份样品
    assert entry["批准反查登记id"] == 4


def test_selecting_trawl_record_for_water_request_is_rejected():
    """选中水样后申请不可自动改引其他样品：归属不符直接拒绝。"""
    analysis_svc = AnalysisRequestService()
    entry, _ = analysis_svc.create_entry({
        "申请样品": "W7",
        "分析项目": "溶解氧测定",
        "分析方法": "碘量法",
    })
    request_id = entry["id"]

    # 尝试把编号不同的登记记录（SAMP-0002，id=2）绑给 W7 申请——归属不同
    bound, msg = analysis_svc.select_source(request_id, 2)
    assert bound is None
    assert "归属不一致" in msg and "不能互相替代" in msg
    # 没有落下错误绑定
    assert store.find("analysis_request", request_id).get("样品来源登记id") is None


def test_same_number_trawl_record_is_distinct_physical_sample():
    """同号 W7 的 T04 拖网样品与 S02 水样是两份实物：清单分列且不能互相替代。"""
    registry_svc = SampleRegistryService()
    sources = registry_svc.list_sources("W7")
    s02 = [s for s in sources if s["采集站位"] == "S02"]
    t04 = [s for s in sources if s["采集站位"] == "T04"]
    assert s02 and t04
    assert s02[0]["来源类型"] != t04[0]["来源类型"]
    # 站位不同 -> 归并被拒，两份记录不能互相替代
    survivor, msg, _ = registry_svc.merge_duplicate(
        s02[0]["registry_id"], t04[0]["registry_id"], evidence="编号相同")
    assert survivor is None and "不能互相替代" in msg


def test_unchecked_in_sample_cannot_be_approved():
    """只登记未入库的样品可以查到出处，但不能用来批准分析（账面未确认拒绝）。"""
    analysis_svc = AnalysisRequestService()
    # 直接建一条绑定 T04（id=5，状态已登记未入库）的记录，绕过选样校验模拟库管侧审批
    entry, _ = analysis_svc.create_entry({
        "申请样品": "W7",
        "分析项目": "浮游生物鉴定",
        "分析方法": "镜检法",
    })
    request_id = entry["id"]
    req = store.find("analysis_request", request_id)
    req["样品来源登记id"] = 5
    req["status"] = "已提交"

    entry, msg = analysis_svc.run_action(request_id, "批准分析")
    assert entry is None
    assert "账面未确认" in msg
    assert "不能用来批准分析" in msg


def test_select_unchecked_in_sample_returns_unconfirmed_rejection():
    """提交选样请求时若证据（账面）无效，应得到账面未确认的拒绝结果。"""
    analysis_svc = AnalysisRequestService()
    entry, _ = analysis_svc.create_entry({
        "申请样品": "W7",
        "分析项目": "浮游生物鉴定",
        "分析方法": "镜检法",
    })
    request_id = entry["id"]
    bound, msg = analysis_svc.select_source(request_id, 5)  # T04 未入库
    assert bound is None
    assert "账面未确认" in msg


# ============================================================
# 3. 归并 S02 重复登记：引用延续 + 回执说明
# ============================================================
def test_merge_duplicate_registry_continues_request_reference():
    analysis_svc = AnalysisRequestService()
    registry_svc = SampleRegistryService()

    # 新申请选中 S02 重复登记 id=6（已入库），先提交
    entry, _ = analysis_svc.create_entry({
        "申请样品": "W7",
        "分析项目": "盐度测定",
        "分析方法": "电导率法",
        "样品来源登记id": 6,
    })
    request_id = entry["id"]
    analysis_svc.run_action(request_id, "提交申请")

    # 库管归并：保留 id=4 作为合并项，重复登记 id=6 归并进去
    survivor, msg, detail = registry_svc.merge_duplicate(
        survivor_id=4, duplicate_id=6,
        evidence="同为S02站位10m层Niskin采水瓶W7，采集记录SR-W7-01与SR-W7-02对应同一水样",
    )
    assert survivor is not None, msg
    assert survivor["id"] == 4
    assert 6 in survivor["归并来源"]

    duplicate = store.find("sample_registry", 6)
    assert duplicate["status"] == "已归并"
    assert duplicate["归并到"] == 4

    # 回执说明：选中的原记录（6）成功延续到合并项（4）
    assert "延续" in msg
    continuations = detail["延续结果"]
    assert any(c["request_id"] == request_id and c["处理"] == "已延续到合并项"
               and c["合并项"] == 4 for c in continuations)

    # 申请上的绑定已自动改引合并项，实验员随后才能取样
    req = store.find("analysis_request", request_id)
    assert req["样品来源登记id"] == 4


def test_merge_without_evidence_is_rejected():
    """无法证明是同一份实物（缺佐证）时不能归并。"""
    registry_svc = SampleRegistryService()
    survivor, msg, _ = registry_svc.merge_duplicate(4, 6, evidence="   ")
    assert survivor is None
    assert "账面未确认" in msg or "佐证" in msg


def test_merge_different_station_samples_is_rejected():
    """S02 与 T04 同号但站位/类型不同，两份记录不能互相替代。"""
    registry_svc = SampleRegistryService()
    survivor, msg, _ = registry_svc.merge_duplicate(
        survivor_id=4, duplicate_id=5,
        evidence="编号都是W7",
    )
    assert survivor is None
    assert "不能互相替代" in msg
    # 两条记录均保持原状
    assert store.find("sample_registry", 5)["status"] == "已登记"
    assert store.find("sample_registry", 4)["status"] == "已入库"


def test_merge_different_sample_number_is_rejected():
    registry_svc = SampleRegistryService()
    # 拿种子里 SAMP-0001（id=1）与 W7（id=4）尝试归并
    survivor, msg, _ = registry_svc.merge_duplicate(4, 1, evidence="无关记录")
    assert survivor is None
    assert "样品编号" in msg


# ============================================================
# 4. 历史批准项保留归并前来源；本次申请沿合并项取样
# ============================================================
def test_historical_approved_request_keeps_pre_merge_source():
    """种子中的历史申请 id=4 批准时引用 id=6，归并后仍可查到归并前来源。"""
    registry_svc = SampleRegistryService()
    analysis_svc = AnalysisRequestService()

    history = store.find("analysis_request", 4)
    assert history["status"] == "已批准"
    assert history["样品来源登记id"] == 6

    # 执行归并 6 -> 4
    survivor, _, _ = registry_svc.merge_duplicate(
        survivor_id=4, duplicate_id=6,
        evidence="S02站位同一水样的重复登记",
    )
    assert survivor is not None

    # 历史申请的冻结快照不被改写，仍指向归并前的登记记录
    history = store.find("analysis_request", 4)
    assert history["样品来源登记id"] == 6  # 绑定不自动改引
    snapshot = history["样品来源快照"]
    assert snapshot["registry_id"] == 6
    assert snapshot["采集站位"] == "S02"
    assert snapshot["来源记录号"] == "SR-W7-02"

    # 反查接口同时给出冻结快照与当前合并项
    detail = analysis_svc.source_detail(4)
    assert detail["冻结快照"]["registry_id"] == 6
    assert detail["原始登记记录"]["status"] == "已归并"
    assert detail["当前取样记录"]["registry_id"] == 4
    assert any("快照已冻结" in item["处理"] for item in detail["来源归并留痕"])


def test_sampling_location_resolves_to_merged_survivor():
    """本次申请归并后凭证取样，取样位置取合并项的实际存放位置。"""
    registry_svc = SampleRegistryService()
    analysis_svc = AnalysisRequestService()

    entry, _ = analysis_svc.create_entry({
        "申请样品": "W7",
        "分析项目": "pH测定",
        "分析方法": "玻璃电极法",
        "样品来源登记id": 6,
    })
    request_id = entry["id"]
    analysis_svc.run_action(request_id, "提交申请")

    # 归并 6 -> 4，引用延续
    registry_svc.merge_duplicate(4, 6, evidence="S02站位同一水样的重复登记")

    # 批准
    entry, msg = analysis_svc.run_action(request_id, "批准分析")
    assert entry is not None, f"归并后沿合并项仍应可批准: {msg}"
    assert entry["批准反查登记id"] == 4

    # 凭证取样：位置是合并项 id=4 的冷库货位，而不是已归并记录的旧货位
    entry, msg = analysis_svc.run_action(request_id, "凭证取样")
    assert entry is not None, msg
    assert entry["status"] == "已取样"
    assert entry["取样位置"] == "冷库A-架2-位3"


def test_sampling_before_approval_is_rejected():
    analysis_svc = AnalysisRequestService()
    entry, _ = analysis_svc.create_entry({
        "申请样品": "W7",
        "分析项目": "pH测定",
        "分析方法": "玻璃电极法",
        "样品来源登记id": 4,
    })
    request_id = entry["id"]
    entry, msg = analysis_svc.run_action(request_id, "凭证取样")
    assert entry is None
    assert "需先经批准" in msg


# ============================================================
# 5. 完整剧本串联（与题目步骤一一对应）
# ============================================================
def test_full_w7_scenario_e2e():
    registry_svc = SampleRegistryService()
    analysis_svc = AnalysisRequestService()

    # (a) 同号 W7 分别来自 S02 和 T04，清单分开列明
    sources = registry_svc.list_sources("W7")
    assert {s["采集站位"] for s in sources} == {"S02", "T04"}

    # (b) 先选 S02（id=4）发申请
    entry, _ = analysis_svc.create_entry({
        "申请样品": "W7",
        "分析项目": "溶解氧测定",
        "分析方法": "碘量法",
        "样品来源登记id": 4,
    })
    new_request_id = entry["id"]
    analysis_svc.run_action(new_request_id, "提交申请")
    analysis_svc.run_action(new_request_id, "批准分析")

    # (c) 再归并一条 S02 的重复登记（id=6 -> id=4）
    survivor, msg, detail = registry_svc.merge_duplicate(
        4, 6, evidence="S02站位10m层同一水样，SR-W7-01/SR-W7-02互证")
    assert survivor is not None
    # 历史批准项（id=4申请）在回执中标记为保留快照
    assert any(c["处理"] == "保留归并前来源快照" for c in detail["延续结果"])

    # (d) 复查历史批准项及本次申请的取样位置
    history_detail = analysis_svc.source_detail(4)  # 种子历史申请
    assert history_detail["冻结快照"]["registry_id"] == 6
    new_detail = analysis_svc.source_detail(new_request_id)
    assert new_detail["当前取样记录"]["registry_id"] == 4
    assert new_detail["当前取样记录"]["存放位置"] == "冷库A-架2-位3"

    # (e) 尝试用 T04 尚未入库的样品批准分析 -> 账面未确认拒绝
    entry, _ = analysis_svc.create_entry({
        "申请样品": "W7",
        "分析项目": "浮游生物鉴定",
        "分析方法": "镜检法",
    })
    trawl_request_id = entry["id"]
    bound, select_msg = analysis_svc.select_source(trawl_request_id, 5)
    assert bound is None and "账面未确认" in select_msg

    # 即使强行绑定后提交批准，同样被拒
    store.find("analysis_request", trawl_request_id)["样品来源登记id"] = 5
    approved, approve_msg = analysis_svc.run_action(trawl_request_id, "批准分析")
    assert approved is None
    assert "账面未确认" in approve_msg
