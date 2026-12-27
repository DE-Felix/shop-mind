<script setup>
import { ref, computed } from 'vue'
const props = defineProps({ options: Array, enabled: Boolean })
const emit = defineEmits(['preview'])
const eligible = computed(() => props.options.filter(x => !x.blocked))
const index = ref(0), reason = ref(''), intact = ref(false), complete = ref(false)
function submit() {
  const { order_id, sku_id } = eligible.value[index.value]
  emit('preview', {order_id, sku_id, reason: reason.value.trim(), intact: intact.value, complete: complete.value})
}
</script>

<template>
  <div v-if="options.length" class="panel">
    <p v-for="item in options.filter(o=>o.blocked)" :key="item.order_id+item.sku_id" class="note">
      {{item.order_id}} · {{item.name}}　{{item.blocked}}
    </p>
    <form v-if="eligible.length && enabled" @submit.prevent="submit">
      <h3>申请退货</h3>
      <select aria-label="退货商品" v-model="index">
        <option v-for="(item,i) in eligible" :value="i" :key="i">{{item.order_id}} · {{item.name}} {{item.color}} × {{item.quantity}}</option>
      </select>
      <p>申请截止 {{eligible[index].deadline}} 23:59（北京时间）</p>
      <input maxlength="200" required v-model="reason" placeholder="填写退货原因" aria-label="退货原因">
      <label><input type="checkbox" v-model="intact">商品完好，无损坏或质量问题</label>
      <label><input type="checkbox" v-model="complete">耳机、充电盒和随盒配件齐全</label>
      <button class="primary" :disabled="!reason.trim()">{{intact && complete ? '核对退货摘要' : '请人工核查'}}</button>
    </form>
    <span v-else-if="eligible.length">已查询 {{eligible.length}} 件可退商品</span>
  </div>
</template>
