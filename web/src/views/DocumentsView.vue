<script setup lang="ts">
import { onMounted, ref } from 'vue'
import type { ContextdApi } from '@/api/client'
import type { ChunkOut, DocumentOut } from '@/api/types'
import { useSettingsStore } from '@/stores/settings'

const props = defineProps<{ api?: ContextdApi }>()
const settings = useSettingsStore()
const client = props.api ?? settings.client

const sourcePath = ref('notes/demo.md')
const content = ref('')
const maxTokens = ref(400)
const overlapTokens = ref(40)
const ingesting = ref(false)
const ingestStatus = ref('')

const docs = ref<DocumentOut[]>([])
const nextCursor = ref<string | null>(null)
const loadingDocs = ref(false)
const selectedDocId = ref<string>('')
const selectedSourcePath = ref<string>('')
const chunks = ref<ChunkOut[]>([])
const loadingChunks = ref(false)
const errorMsg = ref('')

async function loadDocuments(append = false): Promise<void> {
  loadingDocs.value = true
  errorMsg.value = ''
  try {
    const page = await client.listDocuments(20, append ? nextCursor.value : null)
    docs.value = append ? [...docs.value, ...page.items] : page.items
    nextCursor.value = page.next_cursor
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '加载文档列表失败'
  } finally {
    loadingDocs.value = false
  }
}

async function handleFileSelect(event: Event): Promise<void> {
  const target = event.target as HTMLInputElement
  const file = target.files?.[0]
  if (!file) return
  sourcePath.value = file.name
  content.value = await file.text()
}

async function submitIngest(): Promise<void> {
  if (!sourcePath.value.trim() || !content.value.trim()) {
    errorMsg.value = '请填写 source_path 与 Markdown 内容'
    return
  }
  ingesting.value = true
  errorMsg.value = ''
  ingestStatus.value = ''
  try {
    const res = await client.createDocument({
      source_path: sourcePath.value.trim(),
      content: content.value,
      max_tokens: maxTokens.value,
      overlap_tokens: overlapTokens.value,
    })
    ingestStatus.value = res.skipped
      ? `内容未变，已跳过重复切分（${res.chunk_count} chunks）`
      : `入库成功：${res.chunk_count} chunks`
    await loadDocuments(false)
    await inspectChunks(res.doc_id, res.source_path)
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '入库失败'
  } finally {
    ingesting.value = false
  }
}

async function inspectChunks(docId: string, path: string): Promise<void> {
  selectedDocId.value = docId
  selectedSourcePath.value = path
  loadingChunks.value = true
  errorMsg.value = ''
  try {
    const res = await client.getDocumentChunks(docId)
    chunks.value = res.chunks
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '加载切块失败'
  } finally {
    loadingChunks.value = false
  }
}

async function removeDocument(docId: string): Promise<void> {
  errorMsg.value = ''
  try {
    await client.deleteDocument(docId)
    if (selectedDocId.value === docId) {
      selectedDocId.value = ''
      selectedSourcePath.value = ''
      chunks.value = []
    }
    await loadDocuments(false)
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '删除文档失败'
  }
}

onMounted(() => {
  if (settings.apiKey || props.api) {
    void loadDocuments(false)
  }
})
</script>

<template>
  <div class="stack-md">
    <div v-if="errorMsg" class="error-banner" role="alert">{{ errorMsg }}</div>

    <section class="card stack-sm">
      <div class="row-between">
        <strong>文档入库（Markdown 结构化切分）</strong>
        <input type="file" accept=".md,.txt,.markdown" @change="handleFileSelect" />
      </div>
      <div class="row-between">
        <input
          v-model="sourcePath"
          data-testid="ingest-source-path"
          class="input mono"
          placeholder="docs/guide.md"
          style="flex: 1; min-width: 200px"
        />
        <label>
          max_tokens:
          <input v-model.number="maxTokens" class="input" type="number" min="32" max="4000" style="width: 80px" />
        </label>
        <label>
          overlap:
          <input v-model.number="overlapTokens" class="input" type="number" min="0" max="500" style="width: 72px" />
        </label>
        <button
          data-testid="ingest-submit-btn"
          class="btn btn-primary"
          type="button"
          :disabled="ingesting"
          @click="submitIngest"
        >
          {{ ingesting ? '入库中...' : '切分并入库' }}
        </button>
      </div>
      <textarea
        v-model="content"
        data-testid="ingest-content"
        class="textarea mono"
        rows="5"
        placeholder="# Title&#10;&#10;在此粘贴 Markdown 文本..."
      />
      <div v-if="ingestStatus" class="badge badge-ok">{{ ingestStatus }}</div>
    </section>

    <div class="grid-2">
      <section class="card stack-sm">
        <div class="row-between">
          <strong>租户文档列表 ({{ docs.length }})</strong>
          <button class="btn" type="button" :disabled="loadingDocs" @click="loadDocuments(false)">
            刷新
          </button>
        </div>
        <div v-if="docs.length === 0" style="color: var(--muted)">暂无文档（请先配置 Key 并刷新或入库）</div>
        <table v-else class="table">
          <thead>
            <tr>
              <th>source_path</th>
              <th>hash</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="doc in docs" :key="doc.doc_id">
              <td class="mono">{{ doc.source_path }}</td>
              <td class="mono">{{ doc.content_hash.slice(0, 8) }}</td>
              <td>
                <div class="pill-list">
                  <button
                    class="btn"
                    type="button"
                    @click="inspectChunks(doc.doc_id, doc.source_path)"
                  >
                    查看 Chunks
                  </button>
                  <button class="btn btn-danger" type="button" @click="removeDocument(doc.doc_id)">
                    删除
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
        <button
          v-if="nextCursor"
          class="btn"
          type="button"
          :disabled="loadingDocs"
          @click="loadDocuments(true)"
        >
          加载下一页
        </button>
      </section>

      <section class="card stack-sm">
        <div class="row-between">
          <strong>切块检查器 {{ selectedSourcePath ? `· ${selectedSourcePath}` : '' }}</strong>
          <span class="badge badge-neutral">{{ chunks.length }} chunks</span>
        </div>
        <div v-if="loadingChunks" style="color: var(--muted)">加载切块中...</div>
        <div v-else-if="chunks.length === 0" style="color: var(--muted)">点击左侧文档查看精确切块与偏移</div>
        <div v-else class="stack-sm">
          <article v-for="ch in chunks" :key="ch.chunk_id" class="card" style="padding: 10px">
            <div class="row-between">
              <span class="mono" style="font-weight: 600">
                #{{ ch.chunk_index }} · {{ ch.heading_path.length ? ch.heading_path.join(' > ') : '(root)' }}
              </span>
              <span class="badge badge-neutral mono">
                chars {{ ch.start_char }}..{{ ch.end_char }} · {{ ch.token_count }} tok
              </span>
            </div>
            <pre class="chunk-pre">{{ ch.content }}</pre>
          </article>
        </div>
      </section>
    </div>
  </div>
</template>
