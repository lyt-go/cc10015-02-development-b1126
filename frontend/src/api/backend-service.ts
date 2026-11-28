import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

// 样品来源清单：凭样品编号返回区分同号样品的全部登记记录（按采集站位/采集记录定位）。
export type SampleSource = {
  registry_id: number
  样品编号: string
  样品类型: string
  采集站位: string
  来源类型: string
  来源记录号: string
  status: string
  账面已确认: boolean
  存放位置: string
  归并到: number | null
}

export async function fetchSampleSources(sampleNo: string): Promise<{ total: number; items: SampleSource[] }> {
  const response = await request(`/api/sample-sources/${encodeURIComponent(sampleNo)}`)
  if (!response.ok) throw new Error('样品来源清单读取失败')
  return await response.json()
}

// 实验员持来源清单为分析申请选定一条具体登记记录。
export async function selectAnalysisSource(requestId: number, registryId: number): Promise<ActionResult> {
  const response = await request(`/api/analysis_request/${requestId}/select-source`, {
    method: 'POST',
    body: JSON.stringify({ registry_id: registryId }),
  })
  return await response.json()
}

// 库管归并同一水样的重复登记。
export async function mergeSampleRegistry(
  survivorId: number,
  duplicateId: number,
  evidence: string,
): Promise<ActionResult> {
  const response = await request('/api/sample_registry/merge', {
    method: 'POST',
    body: JSON.stringify({ survivor_id: survivorId, duplicate_id: duplicateId, evidence }),
  })
  return await response.json()
}

// 批准结果反查样品来源（归并前冻结快照 + 当前合并项）。
export async function fetchAnalysisSource(requestId: number): Promise<Record<string, any>> {
  const response = await request(`/api/analysis_request/${requestId}/source`)
  if (!response.ok) throw new Error('样品来源反查失败')
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export async function fetchSnapshot(key: string): Promise<Record<string, any>> {
  const response = await request(`/api/snapshot/${key}`)
  if (!response.ok) throw new Error('跨模块快照读取失败')
  return await response.json()
}
