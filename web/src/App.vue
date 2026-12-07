<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink, RouterView } from 'vue-router'
import { useSettingsStore } from '@/stores/settings'

const settings = useSettingsStore()
const keyDraft = ref(settings.apiKey)
const savedNotice = ref(false)

function applyKey(): void {
  settings.setApiKey(keyDraft.value)
  savedNotice.value = true
  window.setTimeout(() => {
    savedNotice.value = false
  }, 1500)
}

onMounted(() => {
  void settings.refreshReadyz()
})
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="brand-nav">
        <span class="brand mono">contextd // 检索诊断控制台</span>
        <nav class="nav-links" aria-label="主导航">
          <RouterLink class="nav-link" to="/documents">文档切块</RouterLink>
          <RouterLink class="nav-link" to="/playground">检索瀑布流</RouterLink>
          <RouterLink class="nav-link" to="/traces">Trace 对比</RouterLink>
          <RouterLink class="nav-link" to="/diagnostics">归因报告</RouterLink>
        </nav>
      </div>
      <div class="auth-bar">
        <span
          data-testid="readyz-badge"
          class="badge"
          :class="settings.readyState === 'ok' ? 'badge-ok' : 'badge-warn'"
          :title="settings.readyDetail"
        >
          readyz: {{ settings.readyState }}
        </span>
        <button class="btn" type="button" @click="settings.refreshReadyz()">刷新探针</button>
        <input
          v-model="keyDraft"
          data-testid="api-key-input"
          class="input mono"
          type="password"
          placeholder="Bearer API Key"
          style="width: 220px"
        />
        <button data-testid="save-key-btn" class="btn btn-primary" type="button" @click="applyKey">
          {{ savedNotice ? '已保存' : '应用 Key' }}
        </button>
      </div>
    </header>
    <main class="main-content">
      <RouterView />
    </main>
  </div>
</template>
