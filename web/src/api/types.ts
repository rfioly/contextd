export type DroppedReason = 'duplicate' | 'budget_exceeded' | 'below_score_threshold'
export type RetrievalMode = 'bm25_only' | 'dense_only' | 'hybrid' | 'hybrid_rerank'
export type DiagnosticStage = 'ok' | 'chunk_miss' | 'recall_miss' | 'rerank_drop' | 'budget_drop'

export interface ReadyzResponse {
  status: string
  checks: {
    database: {
      ok: boolean
      detail: string
    }
  }
}

export interface DocumentCreateRequest {
  source_path: string
  content: string
  metadata?: Record<string, unknown>
  max_tokens?: number
  overlap_tokens?: number
}

export interface DocumentCreateResponse {
  doc_id: string
  source_path: string
  chunk_count: number
  skipped: boolean
}

export interface DocumentOut {
  doc_id: string
  source_path: string
  content_hash: string
  metadata: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface DocumentPage {
  items: DocumentOut[]
  next_cursor: string | null
}

export interface ChunkOut {
  chunk_id: string
  chunk_index: number
  heading_path: string[]
  content: string
  start_char: number
  end_char: number
  token_count: number
}

export interface DocumentChunksResponse {
  doc_id: string
  source_path: string
  chunks: ChunkOut[]
}

export interface Chunk {
  chunk_id: string
  doc_id: string
  tenant_id: string
  source_path: string
  chunk_index: number
  heading_path: string[]
  content: string
  start_char: number
  end_char: number
  token_count: number
  metadata: Record<string, unknown>
}

export interface PackedChunk {
  chunk: Chunk
  rank: number
  score: number
  citation: string
  stage_scores: Record<string, number>
}

export interface DroppedChunk {
  chunk_id: string
  doc_id: string
  source_path: string
  heading_path: string[]
  score: number
  token_count: number
  reason: DroppedReason
}

export interface TokenStats {
  candidate_tokens_total: number
  packed_tokens_total: number
  saved_tokens: number
  compression_ratio: number
}

export interface RetrieveRequest {
  query: string
  mode?: RetrievalMode
  top_k?: number
  candidate_k?: number
  max_tokens?: number
  min_score?: number | null
  dedup_threshold?: number
  prefix_cache_order?: boolean
}

export interface RetrieveResponse {
  trace_id: string
  mode: RetrievalMode
  context_text: string
  packed_chunks: PackedChunk[]
  dropped_chunks: DroppedChunk[]
  stage_timings_ms: Record<string, number>
  token_stats: TokenStats
}

export interface TraceSummaryOut {
  trace_id: string
  query: string
  mode: string
  total_ms: number
  created_at: string
}

export interface TracePage {
  items: TraceSummaryOut[]
  next_cursor: string | null
}

export interface StageCandidateSnapshot {
  chunk_id: string
  doc_id: string
  source_path: string
  score: number
  rank: number
}

export interface RetrievalTrace {
  trace_id: string
  tenant_id: string
  ts_utc: string
  query: string
  mode: RetrievalMode
  top_k: number
  max_tokens: number
  sparse_candidates: StageCandidateSnapshot[]
  dense_candidates: StageCandidateSnapshot[]
  fused_candidates: StageCandidateSnapshot[]
  reranked_candidates: StageCandidateSnapshot[]
  packed_chunks: PackedChunk[]
  dropped_chunks: DroppedChunk[]
  stage_timings_ms: Record<string, number>
  token_stats: TokenStats
}

export interface SampleDiagnosis {
  sample_id: string
  query: string
  split: 'dev' | 'test'
  stage: DiagnosticStage
  detail: string
  bm25_hit: boolean
  dense_hit: boolean
  rrf_hit: boolean
  rerank_hit: boolean
  packed_hit: boolean
  first_hit_rank: number | null
  dropped_reason: DroppedReason | null
  trace_id: string
}

export interface DiagnosticReport {
  dataset_name: string
  split: 'dev' | 'test' | 'all'
  mode: RetrievalMode
  top_k: number
  max_tokens: number
  total_samples: number
  recall_at_5: number
  recall_at_10: number
  mrr: number
  ndcg_at_10: number
  pack_hit_rate: number
  stage_breakdown: Record<DiagnosticStage, number>
  avg_total_ms: number
  avg_packed_tokens: number
  samples: SampleDiagnosis[]
}

export interface DiagnosticReportSummary {
  report_id: string
  dataset_name: string
  split: string
  mode: string
  total_samples: number
  pack_hit_rate: number
  created_at: string
}

export interface DiagnosticReportPage {
  items: DiagnosticReportSummary[]
  next_cursor: string | null
}

export interface GroundTruthSpan {
  file_path: string
  heading_path?: string[] | null
  verbatim_quote: string
}

export interface EvalSample {
  sample_id: string
  query: string
  split: 'dev' | 'test'
  expected_spans: GroundTruthSpan[]
}

export interface DiagnosticRunRequest {
  dataset_name?: string
  split?: 'dev' | 'test' | 'all'
  mode?: RetrievalMode
  top_k?: number
  candidate_k?: number
  max_tokens?: number
  dedup_threshold?: number
  samples: EvalSample[]
}

export interface DiagnosticRunResponse {
  report_id: string
  report: DiagnosticReport
}
