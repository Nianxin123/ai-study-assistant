<script setup>
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import {
  Check,
  Eye,
  EyeOff,
  KeyRound,
  LoaderCircle,
  LockKeyhole,
  Server,
  Sparkles,
  X,
} from 'lucide-vue-next'
import { api } from '../lib/api'

const props = defineProps({
  open: { type: Boolean, default: false },
  settings: { type: Object, default: () => ({}) },
})

const emit = defineEmits(['close', 'saved', 'toast'])

const presets = [
  {
    name: 'DeepSeek',
    baseUrl: 'https://api.deepseek.com/v1',
    model: 'deepseek-chat',
  },
  {
    name: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
  },
  {
    name: '通义千问',
    baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'qwen-plus',
  },
  {
    name: '本地 Ollama',
    baseUrl: 'http://localhost:11434/v1',
    model: 'llama3.1',
  },
]

const form = reactive({
  api_key: '',
  base_url: '',
  model: 'gpt-4o-mini',
})
const saving = ref(false)
const showKey = ref(false)
const formError = ref('')
const firstInput = ref(null)

const isLocalEndpoint = computed(() =>
  /localhost|127\.0\.0\.1|0\.0\.0\.0/.test(form.base_url),
)
const activePreset = computed(
  () =>
    presets.find(
      (preset) =>
        preset.baseUrl === form.base_url && preset.model === form.model,
    )?.name || '',
)
const keyPlaceholder = computed(() =>
  props.settings.has_api_key
    ? `已保存 ${props.settings.api_key_masked}，留空则保持不变`
    : 'sk-… / 你的 API Key',
)

watch(
  () => props.open,
  async (open) => {
    if (!open) return
    formError.value = ''
    form.api_key = ''
    form.base_url = props.settings.base_url || ''
    form.model = props.settings.model || 'gpt-4o-mini'
    showKey.value = false
    await nextTick()
    firstInput.value?.focus()
  },
)

function choosePreset(preset) {
  form.base_url = preset.baseUrl
  form.model = preset.model
  formError.value = ''
}

function close() {
  if (saving.value) return
  emit('close')
}

async function submit() {
  formError.value = ''
  const baseUrl = form.base_url.trim()
  const model = form.model.trim()
  const key = form.api_key.trim()

  if (!model) {
    formError.value = '请填写模型名称。'
    return
  }
  if (baseUrl && !/^https?:\/\//i.test(baseUrl)) {
    formError.value = '接口地址需要以 http:// 或 https:// 开头。'
    return
  }
  if (!key && !props.settings.has_api_key && !isLocalEndpoint.value) {
    formError.value = '请填写 API Key；本地模型可使用 localhost 地址并留空密钥。'
    return
  }

  saving.value = true
  try {
    const payload = {
      base_url: baseUrl,
      model,
    }
    if (key) payload.api_key = key
    const updated = await api.saveSettings(payload)
    emit('saved', updated)
    emit('toast', {
      message: updated.configured
        ? '模型已连接，可以开始 AI 问答了。'
        : '配置已保存，但模型尚未就绪。',
      type: updated.configured ? 'success' : 'error',
    })
    emit('close')
  } catch (error) {
    formError.value = error.message
  } finally {
    saving.value = false
  }
}

function onKeydown(event) {
  if (event.key === 'Escape' && props.open) close()
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <Transition name="fade">
      <div v-if="open" class="modal-backdrop" @click.self="close">
        <section
          class="modal-panel settings-panel"
          role="dialog"
          aria-modal="true"
          aria-labelledby="settings-title"
        >
          <button class="settings-close" type="button" aria-label="关闭" @click="close">
            <X :size="18" />
          </button>

          <header class="settings-header">
            <span class="settings-mark"><Sparkles :size="19" /></span>
            <span class="eyebrow">MODEL CONNECTION</span>
            <h2 id="settings-title">为知页接入<br />一颗<em>会思考的心</em></h2>
            <p>
              支持 OpenAI、DeepSeek、通义千问等 OpenAI 兼容接口。不配置也能使用，只是回答会以资料原文摘录为主。
            </p>
            <div class="current-state" :class="{ online: settings.configured }">
              <span class="state-dot"></span>
              <div>
                <strong>{{ settings.configured ? '模型已连接' : '当前为本地检索模式' }}</strong>
                <small>
                  {{
                    settings.configured
                      ? `${settings.model}${settings.base_url ? ' · ' + settings.base_url : ''}`
                      : '填写下方配置后立即生效'
                  }}
                </small>
              </div>
              <Check v-if="settings.configured" :size="15" />
            </div>
          </header>

          <form id="settings-form" class="settings-body" @submit.prevent="submit">
            <div class="field-group">
              <label>快速配置</label>
              <div class="preset-row">
                <button
                  v-for="preset in presets"
                  :key="preset.name"
                  type="button"
                  :class="{ selected: activePreset === preset.name }"
                  @click="choosePreset(preset)"
                >
                  {{ preset.name }}
                </button>
              </div>
            </div>

            <div class="field-group">
              <label for="settings-base-url">
                <Server :size="13" />
                接口地址
              </label>
              <input
                id="settings-base-url"
                ref="firstInput"
                v-model="form.base_url"
                type="url"
                autocomplete="off"
                placeholder="https://api.deepseek.com/v1"
                :disabled="saving"
              />
              <p class="field-hint">需要是 OpenAI 兼容的 /v1 接口地址。</p>
            </div>

            <div class="form-grid">
              <div class="field-group">
                <label for="settings-model">模型名称</label>
                <input
                  id="settings-model"
                  v-model="form.model"
                  type="text"
                  autocomplete="off"
                  placeholder="deepseek-chat"
                  :disabled="saving"
                />
              </div>
              <div class="field-group">
                <label for="settings-api-key">
                  <KeyRound :size="13" />
                  API Key
                </label>
                <div class="key-input">
                  <input
                    id="settings-api-key"
                    v-model="form.api_key"
                    :type="showKey ? 'text' : 'password'"
                    autocomplete="new-password"
                    :placeholder="keyPlaceholder"
                    :disabled="saving"
                  />
                  <button
                    type="button"
                    :aria-label="showKey ? '隐藏密钥' : '显示密钥'"
                    @click="showKey = !showKey"
                  >
                    <EyeOff v-if="showKey" :size="15" />
                    <Eye v-else :size="15" />
                  </button>
                </div>
                <p v-if="isLocalEndpoint" class="field-hint local-hint">
                  本地接口可留空密钥。
                </p>
              </div>
            </div>

            <div v-if="formError" class="form-error">{{ formError }}</div>

            <div class="security-note">
              <LockKeyhole :size="15" />
              <p>
                密钥仅保存在这台电脑的 <code>backend/data/settings.json</code>
                中，不会回传到浏览器或发送给其他服务。你可以随时在这里覆盖它。
              </p>
            </div>
          </form>

          <footer class="settings-footer">
            <span>学习计划与问答共用这套模型配置</span>
            <div class="footer-buttons">
              <button class="quiet-button" type="button" :disabled="saving" @click="close">
                取消
              </button>
              <button
                class="primary-button"
                type="submit"
                form="settings-form"
                :disabled="saving"
              >
                <LoaderCircle v-if="saving" :size="14" class="spin" />
                <Sparkles v-else :size="14" />
                {{ saving ? '正在保存…' : '保存并连接' }}
              </button>
            </div>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.settings-panel {
  position: relative;
  display: flex;
  width: min(640px, 100%);
  max-height: min(760px, calc(100dvh - 48px));
  flex-direction: column;
  overflow: hidden;
}

.settings-close {
  position: absolute;
  top: 20px;
  right: 20px;
  z-index: 2;
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 50%;
  background: rgba(255, 253, 248, 0.6);
  color: var(--muted);
  transition: background 160ms ease, color 160ms ease;
}

.settings-close:hover {
  background: var(--surface-bright);
  color: var(--ink);
}

.settings-header {
  flex: 0 0 auto;
  padding: 34px 38px 24px;
  border-bottom: 1px solid var(--line);
  background:
    radial-gradient(circle at 90% 0%, rgba(195, 169, 121, 0.17), transparent 34%),
    transparent;
}

.settings-mark {
  display: grid;
  width: 39px;
  height: 39px;
  margin-bottom: 18px;
  place-items: center;
  border: 1px solid rgba(184, 71, 45, 0.17);
  border-radius: 50%;
  background: var(--accent-wash);
  color: var(--accent-deep);
}

.settings-header h2 {
  margin-top: 8px;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: clamp(27px, 4vw, 35px);
  font-weight: 500;
  letter-spacing: 0.035em;
  line-height: 1.42;
}

.settings-header h2 em {
  color: var(--accent);
  font-style: normal;
}

.settings-header > p {
  max-width: 490px;
  margin-top: 11px;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.85;
}

.current-state {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 19px;
  padding: 10px 12px;
  border: 1px solid rgba(177, 132, 61, 0.17);
  border-radius: 8px;
  background: rgba(238, 227, 202, 0.36);
}

.current-state.online {
  border-color: rgba(73, 102, 73, 0.18);
  background: rgba(230, 238, 227, 0.48);
}

.state-dot {
  width: 7px;
  height: 7px;
  flex: 0 0 auto;
  border-radius: 50%;
  background: var(--gold);
  box-shadow: 0 0 0 4px rgba(172, 133, 72, 0.1);
}

.current-state.online .state-dot {
  background: #6d875f;
  box-shadow: 0 0 0 4px rgba(109, 135, 95, 0.1);
}

.current-state > div {
  min-width: 0;
  flex: 1;
}

.current-state strong {
  display: block;
  color: var(--ink-soft);
  font-size: 9.5px;
  font-weight: 500;
}

.current-state small {
  display: block;
  overflow: hidden;
  margin-top: 1px;
  color: var(--muted);
  font-size: 8.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.current-state > svg {
  flex: 0 0 auto;
  color: var(--forest);
}

.settings-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 24px 38px 27px;
}

.field-group {
  margin-bottom: 18px;
}

.field-group label {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-bottom: 7px;
  color: var(--ink-soft);
  font-size: 9.5px;
  font-weight: 500;
  letter-spacing: 0.05em;
}

.field-group input {
  width: 100%;
  height: 38px;
  padding: 0 11px;
  border: 1px solid var(--line);
  border-radius: 7px;
  outline: 0;
  background: rgba(255, 253, 248, 0.5);
  color: var(--ink);
  font-size: 10.5px;
  transition: border-color 160ms ease, background 160ms ease, box-shadow 160ms ease;
}

.field-group input::placeholder {
  color: var(--faint);
}

.field-group input:focus {
  border-color: rgba(184, 71, 45, 0.42);
  background: var(--surface-bright);
  box-shadow: 0 0 0 3px rgba(184, 71, 45, 0.04);
}

.field-group input:disabled {
  opacity: 0.65;
}

.field-hint {
  margin-top: 5px;
  color: var(--faint);
  font-size: 8px;
  line-height: 1.6;
}

.local-hint {
  color: var(--forest);
}

.preset-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.preset-row button {
  padding: 6px 11px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: rgba(255, 253, 248, 0.45);
  color: var(--muted);
  font-size: 9px;
  transition: border-color 160ms ease, background 160ms ease, color 160ms ease;
}

.preset-row button:hover {
  border-color: var(--line-strong);
  color: var(--ink);
}

.preset-row button.selected {
  border-color: var(--ink);
  background: var(--ink);
  color: var(--surface-bright);
}

.form-grid {
  display: grid;
  grid-template-columns: 1fr 1.15fr;
  gap: 13px;
}

.key-input {
  position: relative;
}

.key-input input {
  padding-right: 38px;
}

.key-input button {
  position: absolute;
  top: 0;
  right: 0;
  display: grid;
  width: 38px;
  height: 38px;
  place-items: center;
  border-radius: 0 7px 7px 0;
  background: transparent;
  color: var(--muted);
}

.key-input button:hover {
  color: var(--ink);
}

.form-error {
  margin: -3px 0 14px;
  padding: 9px 11px;
  border: 1px solid rgba(184, 71, 45, 0.2);
  border-radius: 6px;
  background: var(--accent-wash);
  color: var(--accent-deep);
  font-size: 9px;
  line-height: 1.65;
}

.security-note {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-top: 5px;
  padding: 12px;
  border: 1px dashed var(--line);
  border-radius: 7px;
  color: var(--muted);
}

.security-note svg {
  flex: 0 0 auto;
  margin-top: 2px;
  color: var(--gold);
}

.security-note p {
  font-size: 8px;
  line-height: 1.75;
}

.security-note code {
  padding: 1px 3px;
  border-radius: 3px;
  background: rgba(40, 47, 37, 0.06);
  font-family: Consolas, monospace;
  font-size: 0.95em;
}

.settings-footer {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 38px 22px;
  border-top: 1px solid var(--line);
  background: rgba(238, 230, 215, 0.32);
}

.settings-footer > span {
  color: var(--faint);
  font-size: 8px;
  line-height: 1.5;
}

.footer-buttons {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 5px;
}

.footer-buttons .primary-button {
  min-height: 36px;
  padding-inline: 16px;
  font-size: 10.5px;
}

.footer-buttons .quiet-button {
  font-size: 10px;
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 620px) {
  .settings-header,
  .settings-body,
  .settings-footer {
    padding-inline: 22px;
  }

  .form-grid {
    grid-template-columns: 1fr;
    gap: 0;
  }

  .settings-footer {
    align-items: stretch;
    flex-direction: column;
    gap: 12px;
  }

  .settings-footer > span {
    text-align: center;
  }

  .footer-buttons {
    justify-content: flex-end;
  }
}

/* Short windows: compact the header so the form keeps a usable scroll area. */
@media (max-height: 720px) {
  .settings-header {
    padding-top: 20px;
    padding-bottom: 15px;
  }

  .settings-mark {
    width: 30px;
    height: 30px;
    margin-bottom: 9px;
  }

  .settings-header h2 {
    margin-top: 4px;
    font-size: clamp(22px, 3vw, 27px);
    line-height: 1.26;
  }

  .settings-header > p {
    margin-top: 7px;
    font-size: 9.5px;
    line-height: 1.65;
  }

  .current-state {
    margin-top: 10px;
    padding: 8px 10px;
  }
}
</style>
