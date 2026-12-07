import { createRouter, createWebHistory } from 'vue-router'
import DocumentsView from '@/views/DocumentsView.vue'
import PlaygroundView from '@/views/PlaygroundView.vue'
import TracesView from '@/views/TracesView.vue'
import DiagnosticsView from '@/views/DiagnosticsView.vue'

export const routes = [
  { path: '/', redirect: '/playground' },
  { path: '/documents', name: 'documents', component: DocumentsView },
  { path: '/playground', name: 'playground', component: PlaygroundView },
  { path: '/traces', name: 'traces', component: TracesView },
  { path: '/diagnostics', name: 'diagnostics', component: DiagnosticsView },
]

export const router = createRouter({
  history: createWebHistory(),
  routes,
})
