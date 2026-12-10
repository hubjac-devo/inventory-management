<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <!-- Budget slider: values are always USD; formatMoney converts for display -->
    <div class="card budget-card">
      <div class="budget-row">
        <label for="budget-range" class="budget-label">{{ t('restocking.budget') }}</label>
        <span class="budget-value">{{ formatMoney(budget) }}</span>
      </div>
      <input
        id="budget-range"
        v-model.number="budget"
        type="range"
        :min="BUDGET_MIN"
        :max="BUDGET_MAX"
        :step="BUDGET_STEP"
        class="budget-slider"
      />
      <div class="budget-scale">
        <span>{{ formatMoney(BUDGET_MIN) }}</span>
        <span>{{ formatMoney(BUDGET_MAX) }}</span>
      </div>
    </div>

    <div v-if="orderSuccess" class="notice success" role="status">{{ orderSuccess }}</div>
    <div v-if="orderError" class="notice danger" role="alert">{{ orderError }}</div>

    <div v-if="loading && !recommendation" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else-if="recommendation">
      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.totalCost') }}</div>
          <div class="stat-value">{{ formatMoney(recommendation.total_cost) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.remainingBudget') }}</div>
          <div class="stat-value">{{ formatMoney(recommendation.remaining_budget) }}</div>
        </div>
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.leadTime') }}</div>
          <div class="stat-value">{{ t('restocking.leadTimeDays', { days: estimatedLeadTime }) }}</div>
        </div>
      </div>

      <div class="card" :class="{ refreshing: loading }">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }} ({{ items.length }})</h3>
          <button
            class="place-order-btn"
            :disabled="items.length === 0 || submitting || loading"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.submitting') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="items.length === 0" class="empty-state">{{ t('restocking.noAffordable') }}</div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.name') }}</th>
                <th>{{ t('restocking.table.category') }}</th>
                <th class="num">{{ t('restocking.table.shortfall') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <!-- SKU is unique per recommendation line, so it is a safe key -->
              <tr v-for="item in items" :key="item.sku">
                <td><strong>{{ item.sku }}</strong></td>
                <td>{{ translateProductName(item.name) }}</td>
                <td>{{ item.category }}</td>
                <td class="num">{{ item.shortfall }}</td>
                <td class="num">{{ item.quantity }}</td>
                <td class="num">{{ formatMoney(item.unit_cost) }}</td>
                <td class="num"><strong>{{ formatMoney(item.line_total) }}</strong></td>
                <td class="num">{{ t('restocking.leadTimeDays', { days: item.lead_time_days }) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency } from '../utils/currency'

const { t, currentCurrency, currentLocale, translateProductName } = useI18n()

// Slider bounds are in USD. Step of 1,000 keeps the number of distinct
// server requests small while dragging.
const BUDGET_MIN = 0
const BUDGET_MAX = 100000
const BUDGET_STEP = 1000
const DEBOUNCE_MS = 250

const budget = ref(25000)
const recommendation = ref(null)
const loading = ref(false)
const error = ref(null)
const submitting = ref(false)
const orderSuccess = ref('')
const orderError = ref('')

// All backend money values are USD; convert to the active currency for display only.
const formatMoney = (amount) => formatCurrency(amount, currentCurrency.value)

const items = computed(() => recommendation.value?.items ?? [])

// The order arrives when its slowest line arrives, so the estimate is the
// maximum lead time across the recommended lines (0 when there are none).
const estimatedLeadTime = computed(() =>
  items.value.reduce((max, item) => Math.max(max, item.lead_time_days), 0)
)

// Stale-response guard: every request gets an increasing id and only the
// latest id may update state. Without this, a slow response for an older
// budget could overwrite the newer one when the slider moves quickly.
let requestId = 0

const loadRecommendations = async () => {
  const myId = ++requestId
  loading.value = true
  error.value = null
  try {
    const data = await api.getRestockRecommendations(budget.value)
    if (myId !== requestId) return // a newer request superseded this one
    recommendation.value = data
  } catch (err) {
    if (myId !== requestId) return
    error.value = t('restocking.loadError')
    console.error('Failed to load recommendations:', err)
  } finally {
    // Only the latest request controls the loading flag
    if (myId === requestId) loading.value = false
  }
}

// Debounce: wait until the slider has been still for DEBOUNCE_MS before fetching,
// so dragging does not fire a request per step.
let debounceTimer = null
watch(budget, () => {
  // A new budget means the previous success/error message no longer applies
  orderSuccess.value = ''
  orderError.value = ''
  clearTimeout(debounceTimer)
  debounceTimer = setTimeout(loadRecommendations, DEBOUNCE_MS)
})

const formatDate = (iso) => {
  const d = new Date(iso)
  if (isNaN(d.getTime())) return iso // validate dates before formatting
  return d.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
    year: 'numeric', month: 'short', day: 'numeric'
  })
}

// Submit exactly what is displayed (sku + quantity only). The server
// re-validates, so a 400 (e.g. over budget or unknown SKU) is shown to the user
// using the server's own detail text.
const placeOrder = async () => {
  if (items.value.length === 0 || submitting.value) return
  submitting.value = true
  orderSuccess.value = ''
  orderError.value = ''
  try {
    const order = await api.createRestockOrder({
      budget: budget.value,
      items: items.value.map(i => ({ sku: i.sku, quantity: i.quantity }))
    })
    orderSuccess.value = t('restocking.orderSuccess', {
      orderNumber: order.order_number,
      date: formatDate(order.expected_delivery)
    })
  } catch (err) {
    orderError.value = err.response?.data?.detail || t('restocking.orderError')
    console.error('Failed to place order:', err)
  } finally {
    submitting.value = false
  }
}

onMounted(loadRecommendations)
onBeforeUnmount(() => clearTimeout(debounceTimer))
</script>

<style scoped>
.budget-card {
  padding: 1.25rem;
  margin-bottom: 1.5rem;
}

.budget-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 0.75rem;
}

.budget-label {
  color: #64748b;
  font-size: 0.875rem;
  font-weight: 600;
}

.budget-value {
  color: #0f172a;
  font-size: 1.5rem;
  font-weight: 700;
}

.budget-slider {
  width: 100%;
  accent-color: #3b82f6;
}

.budget-scale {
  display: flex;
  justify-content: space-between;
  color: #94a3b8;
  font-size: 0.75rem;
  margin-top: 0.25rem;
}

.notice {
  padding: 0.75rem 1rem;
  border-radius: 8px;
  margin-bottom: 1rem;
  font-size: 0.875rem;
  font-weight: 500;
  border: 1px solid;
}

.notice.success {
  background: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.notice.danger {
  background: #fef2f2;
  border-color: #fecaca;
  color: #b91c1c;
}

.place-order-btn {
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 8px;
  padding: 0.5rem 1.25rem;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.2s;
}

.place-order-btn:hover:not(:disabled) {
  background: #334155;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

/* Dim the table while a newer budget is being fetched */
.refreshing {
  opacity: 0.6;
  transition: opacity 0.2s;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: #64748b;
}

.num {
  text-align: right;
}
</style>
