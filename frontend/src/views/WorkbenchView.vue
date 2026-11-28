<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <!-- 样品登记：凭样品编号查来源清单，区分同号不同物；库管归并重复登记 -->
    <section v-if="meta.key === 'sample_registry'" class="domain-panel" data-testid="source-panel">
      <h3>样品来源清单</h3>
      <form class="inline-form" @submit.prevent="loadSources">
        <input v-model="sourceQuery" data-testid="source-query-input" placeholder="输入样品编号，如 W7" />
        <button class="btn" data-testid="source-query-btn" type="submit">查来源</button>
      </form>
      <table v-if="sources.length" class="data-table compact">
        <thead>
          <tr>
            <th>登记记录</th><th>样品编号</th><th>样品类型</th><th>采集站位</th>
            <th>来源类型</th><th>采集记录</th><th>账面状态</th><th>存放位置</th><th>归并去向</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in sources" :key="s.registry_id" :data-testid="`source-row-${s.registry_id}`">
            <td>#{{ s.registry_id }}</td>
            <td>{{ s.样品编号 }}</td>
            <td>{{ s.样品类型 }}</td>
            <td>{{ s.采集站位 }}</td>
            <td>{{ s.来源类型 }}</td>
            <td>{{ s.来源记录号 || '—' }}</td>
            <td>
              <span :class="s.账面已确认 ? 'tag ok' : 'tag warn'">{{ s.status }}</span>
            </td>
            <td>{{ s.存放位置 || '—' }}</td>
            <td>{{ s.归并到 ? `已归并到 #${s.归并到}` : '—' }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else-if="sourceQueried" class="empty-state">未查到该样品编号的登记记录</p>

      <h3>归并重复登记</h3>
      <form class="inline-form" @submit.prevent="submitMerge">
        <input v-model.number="mergeForm.survivor" data-testid="merge-survivor" placeholder="保留的合并项登记id" />
        <input v-model.number="mergeForm.duplicate" data-testid="merge-duplicate" placeholder="被归并的重复登记id" />
        <input v-model="mergeForm.evidence" data-testid="merge-evidence" placeholder="同一实物佐证（站位与采集记录对应关系）" />
        <button class="btn primary" data-testid="merge-submit" type="submit">归并</button>
      </form>
      <p v-if="mergeReceipt" class="merge-receipt" :class="{ 'error-text': !mergeOk }" data-testid="merge-receipt">
        {{ mergeReceipt }}
      </p>
    </section>

    <!-- 分析申请：选定来源清单中的具体登记记录；批准后反查样品出处与取样位置 -->
    <section v-if="meta.key === 'analysis_request'" class="domain-panel" data-testid="analysis-panel">
      <h3>选定样品来源</h3>
      <form class="inline-form" @submit.prevent="submitSelectSource">
        <input v-model.number="selectForm.requestId" data-testid="select-request" placeholder="分析申请id" />
        <input v-model.number="selectForm.registryId" data-testid="select-registry" placeholder="来源清单登记记录id" />
        <button class="btn primary" data-testid="select-submit" type="submit">选定来源</button>
      </form>
      <h3>批准结果反查样品来源</h3>
      <form class="inline-form" @submit.prevent="loadSourceDetail">
        <input v-model.number="detailRequestId" data-testid="detail-request" placeholder="已批准申请id" />
        <button class="btn" data-testid="detail-btn" type="submit">反查出处</button>
      </form>
      <div v-if="sourceDetail" class="source-detail" data-testid="source-detail">
        <p>选中登记记录：#{{ sourceDetail.选中登记记录id }}（{{ sourceDetail.申请样品 }}）</p>
        <p v-if="sourceDetail.冻结快照">
          归并前冻结快照：#{{ sourceDetail.冻结快照.registry_id }} /
          {{ sourceDetail.冻结快照.采集站位 }} / {{ sourceDetail.冻结快照.来源记录号 }}
        </p>
        <p v-if="sourceDetail.当前取样记录">
          当前取样位置：#{{ sourceDetail.当前取样记录.registry_id }}
          （{{ sourceDetail.当前取样记录.采集站位 }}）{{ sourceDetail.当前取样记录.存放位置 }}
        </p>
      </div>
    </section>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button v-for="action in meta.actions" :key="action" class="link" type="button"
              :data-testid="`action-${row.id}-${action}`" @click="runAction(action, row)">{{ action }}</button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">暂无{{ meta.name }}数据，可先登记{{ meta.entity }}</td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import {
  createEntry,
  downloadEntries,
  fetchAnalysisSource,
  fetchSampleSources,
  listEntries,
  mergeSampleRegistry,
  moduleMeta,
  runAction as applyAction,
  selectAnalysisSource,
  type SampleSource,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// 样品来源清单与归并
const sourceQuery = ref('W7')
const sources = ref<SampleSource[]>([])
const sourceQueried = ref(false)
const mergeForm = reactive({ survivor: null as number | null, duplicate: null as number | null, evidence: '' })
const mergeReceipt = ref('')
const mergeOk = ref(false)

// 分析申请选样与来源反查
const selectForm = reactive({ requestId: null as number | null, registryId: null as number | null })
const detailRequestId = ref<number | null>(null)
const sourceDetail = ref<Record<string, any> | null>(null)

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((r) => r.status === meta.statuses[1]).length },
  { label: meta.metrics[2], value: rows.value.filter((r) => r.status === meta.statuses[meta.statuses.length - 1]).length },
])

const statusSummary = computed(() =>
  meta.statuses.map((s) => ({ status: s, count: rows.value.filter((r) => String(r.status) === s).length })),
)

function resetFilters() { filters.value = {}; void reload() }

async function exportRows() {
  errorMessage.value = ''
  try { await downloadEntries(meta.key, filters.value) }
  catch (e) { errorMessage.value = e instanceof Error ? e.message : '导出失败' }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((f) => [f, '']))
  errorMessage.value = ''; showCreate.value = true
}

async function submitCreate() {
  creating.value = true; errorMessage.value = ''
  try {
    const r = await createEntry(meta.key, createValues.value)
    if (!r.ok) throw new Error(r.message)
    showCreate.value = false; await reload()
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '登记失败' }
  finally { creating.value = false }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const r = await applyAction(meta.key, Number(row.id), action)
    if (!r.ok) throw new Error(r.message)
    await reload()
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '操作失败' }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items; total.value = payload.total
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '业务列表读取失败' }
}

async function loadSources() {
  errorMessage.value = ''
  sourceQueried.value = true
  sources.value = []
  if (!sourceQuery.value.trim()) return
  try {
    const payload = await fetchSampleSources(sourceQuery.value.trim())
    sources.value = payload.items
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '样品来源清单读取失败' }
}

async function submitMerge() {
  errorMessage.value = ''
  mergeReceipt.value = ''
  if (!mergeForm.survivor || !mergeForm.duplicate) {
    mergeOk.value = false
    mergeReceipt.value = '请填写合并项与重复登记的登记记录id'
    return
  }
  try {
    const r = await mergeSampleRegistry(mergeForm.survivor, mergeForm.duplicate, mergeForm.evidence)
    mergeOk.value = r.ok
    mergeReceipt.value = r.message
    if (r.ok) {
      mergeForm.evidence = ''
      await Promise.all([reload(), loadSources()])
    }
  } catch (e) {
    mergeOk.value = false
    mergeReceipt.value = e instanceof Error ? e.message : '归并请求失败'
  }
}

async function submitSelectSource() {
  errorMessage.value = ''
  if (!selectForm.requestId || !selectForm.registryId) {
    errorMessage.value = '请填写分析申请id与来源登记记录id'
    return
  }
  try {
    const r = await selectAnalysisSource(selectForm.requestId, selectForm.registryId)
    if (!r.ok) throw new Error(r.message)
    await reload()
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '选定来源失败' }
}

async function loadSourceDetail() {
  errorMessage.value = ''
  sourceDetail.value = null
  if (!detailRequestId.value) return
  try {
    sourceDetail.value = await fetchAnalysisSource(detailRequestId.value)
  } catch (e) { errorMessage.value = e instanceof Error ? e.message : '来源反查失败' }
}

onMounted(reload)
</script>

<style scoped>
.modal-backdrop { position:fixed; inset:0; background:rgba(0,0,0,.35); display:flex; align-items:center; justify-content:center; z-index:100; }
.modal { background:#fff; border-radius:8px; padding:24px; width:480px; max-height:80vh; overflow-y:auto; }
.create-field { display:flex; flex-direction:column; gap:4px; margin-bottom:12px; }
.create-field span { font-size:13px; color:var(--text-secondary,#4a5568); }
.create-field input { padding:6px 8px; border:1px solid var(--border-color,#e2e8f0); border-radius:4px; font-size:13px; }
.domain-panel { border:1px solid var(--border-color,#e2e8f0); border-radius:8px; padding:16px; margin-bottom:20px; background:#f8fafc; }
.domain-panel h3 { margin:0 0 10px; font-size:15px; }
.domain-panel h3:not(:first-child) { margin-top:18px; }
.inline-form { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
.inline-form input { padding:6px 8px; border:1px solid var(--border-color,#e2e8f0); border-radius:4px; font-size:13px; min-width:160px; }
.data-table.compact { margin-top:12px; font-size:12px; }
.tag { display:inline-block; padding:2px 8px; border-radius:10px; font-size:12px; }
.tag.ok { background:#e6fffa; color:#234e52; }
.tag.warn { background:#fff5f5; color:#c53030; }
.merge-receipt { margin-top:10px; font-size:13px; color:#2f855a; }
.source-detail { margin-top:10px; font-size:13px; line-height:1.8; }
</style>