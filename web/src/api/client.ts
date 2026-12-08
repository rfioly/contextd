import type {
  DiagnosticReport,
  DiagnosticReportPage,
  DiagnosticRunRequest,
  DiagnosticRunResponse,
  DocumentChunksResponse,
  DocumentCreateRequest,
  DocumentCreateResponse,
  DocumentPage,
  ReadyzResponse,
  RetrievalTrace,
  RetrieveRequest,
  RetrieveResponse,
  TracePage,
} from './types'

export class ApiError extends Error {
  readonly status: number
  readonly detail: string

  constructor(status: number, detail: string) {
    const prefix = status === 401 ? '鉴权失败 (401)' : `请求错误 (${status})`
    super(`${prefix}: ${detail}`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

export type FetchFn = typeof fetch

export class ContextdClient {
  private readonly getApiKey: () => string
  private readonly baseUrl: string
  private readonly fetchImpl: FetchFn

  constructor(
    getApiKey: () => string,
    baseUrl = '',
    fetchImpl: FetchFn = (...args) => globalThis.fetch(...args),
  ) {
    this.getApiKey = getApiKey
    this.baseUrl = baseUrl.replace(/\/+$/, '')
    this.fetchImpl = fetchImpl
  }

  private buildUrl(path: string, query?: Record<string, string | number | undefined>): string {
    const url = `${this.baseUrl}${path}`
    if (!query) return url
    const params = new URLSearchParams()
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== '') {
        params.set(k, String(v))
      }
    }
    const qs = params.toString()
    return qs ? `${url}?${qs}` : url
  }

  private async request<T>(
    path: string,
    options: {
      method?: string
      body?: unknown
      query?: Record<string, string | number | undefined>
      auth?: boolean
    } = {},
  ): Promise<T> {
    const headers: Record<string, string> = {}
    if (options.auth !== false) {
      const key = this.getApiKey().trim()
      if (key) {
        headers['Authorization'] = `Bearer ${key}`
      }
    }
    const init: RequestInit = {
      method: options.method ?? 'GET',
      headers,
    }
    if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json'
      init.body = JSON.stringify(options.body)
    }

    let resp: Response
    try {
      resp = await this.fetchImpl(this.buildUrl(path, options.query), init)
    } catch (err) {
      const msg = err instanceof Error ? err.message : '网络请求失败'
      throw new ApiError(0, `无法连接后端服务，请确认 contextd API 已启动 (${msg})`)
    }
    if (!resp.ok) {
      let detail = resp.statusText || 'Unknown error'
      try {
        const text = await resp.text()
        if (text) {
          const parsed = JSON.parse(text) as { detail?: unknown }
          detail = typeof parsed.detail === 'string' ? parsed.detail : text
        }
      } catch {
        // Keep statusText when error body is not JSON
      }
      throw new ApiError(resp.status, detail)
    }

    if (resp.status === 204) {
      return undefined as T
    }
    return (await resp.json()) as T
  }

  readyz(): Promise<ReadyzResponse> {
    return this.request<ReadyzResponse>('/readyz', { auth: false })
  }

  listDocuments(limit = 20, cursor?: string | null): Promise<DocumentPage> {
    return this.request<DocumentPage>('/v1/documents', {
      query: { limit, cursor: cursor ?? undefined },
    })
  }

  createDocument(payload: DocumentCreateRequest): Promise<DocumentCreateResponse> {
    return this.request<DocumentCreateResponse>('/v1/documents', {
      method: 'POST',
      body: payload,
    })
  }

  getDocumentChunks(docId: string): Promise<DocumentChunksResponse> {
    return this.request<DocumentChunksResponse>(`/v1/documents/${encodeURIComponent(docId)}/chunks`)
  }

  deleteDocument(docId: string): Promise<void> {
    return this.request<void>(`/v1/documents/${encodeURIComponent(docId)}`, {
      method: 'DELETE',
    })
  }

  retrieve(payload: RetrieveRequest): Promise<RetrieveResponse> {
    return this.request<RetrieveResponse>('/v1/retrieve', {
      method: 'POST',
      body: payload,
    })
  }

  listTraces(limit = 20, cursor?: string | null): Promise<TracePage> {
    return this.request<TracePage>('/v1/traces', {
      query: { limit, cursor: cursor ?? undefined },
    })
  }

  getTrace(traceId: string): Promise<RetrievalTrace> {
    return this.request<RetrievalTrace>(`/v1/traces/${encodeURIComponent(traceId)}`)
  }

  listDiagnosticReports(limit = 20, cursor?: string | null): Promise<DiagnosticReportPage> {
    return this.request<DiagnosticReportPage>('/v1/diagnostics/reports', {
      query: { limit, cursor: cursor ?? undefined },
    })
  }

  getDiagnosticReport(reportId: string): Promise<DiagnosticReport> {
    return this.request<DiagnosticReport>(
      `/v1/diagnostics/reports/${encodeURIComponent(reportId)}`,
    )
  }

  runDiagnostics(payload: DiagnosticRunRequest): Promise<DiagnosticRunResponse> {
    return this.request<DiagnosticRunResponse>('/v1/diagnostics/run', {
      method: 'POST',
      body: payload,
    })
  }
}

export interface ContextdApi {
  readyz(): Promise<ReadyzResponse>
  listDocuments(limit?: number, cursor?: string | null): Promise<DocumentPage>
  createDocument(payload: DocumentCreateRequest): Promise<DocumentCreateResponse>
  getDocumentChunks(docId: string): Promise<DocumentChunksResponse>
  deleteDocument(docId: string): Promise<void>
  retrieve(payload: RetrieveRequest): Promise<RetrieveResponse>
  listTraces(limit?: number, cursor?: string | null): Promise<TracePage>
  getTrace(traceId: string): Promise<RetrievalTrace>
  listDiagnosticReports(limit?: number, cursor?: string | null): Promise<DiagnosticReportPage>
  getDiagnosticReport(reportId: string): Promise<DiagnosticReport>
  runDiagnostics(payload: DiagnosticRunRequest): Promise<DiagnosticRunResponse>
}
