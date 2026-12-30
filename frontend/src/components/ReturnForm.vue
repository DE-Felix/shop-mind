<script setup>
import { ref, computed } from 'vue'
const props = defineProps({ options: Array, enabled: Boolean })
const emit = defineEmits(['preview'])
// 服务端为受限的订单明细提供 blocked 原因。模板单独展示这些原因，下拉框的索引始终对应筛选后的列表。
const eligible = computed(() => props.options.filter(x => !x.blocked))
const index = ref(0), reason = ref(''), intact = ref(false), complete = ref(false)
function submit() {
  // 未勾选完好或齐全也可申请人工核查。此处只请求预览，建单还需用户确认操作卡。
  const { order_id, sku_id } = eligible.value[index.value]
  emit('preview', {order_id, sku_id, reason: reason.value.trim(), intact: intact.value, complete: complete.value})
}
</script>

<template>
  <div v-if="options.length" class="panel">
    <p v-for="item in options.filter(o=>o.blocked)" :key="item.order_id+item.sku_id" class="note">
      {{item.order_id}} · {{item.name}}　{{item.blocked}}
    </p>
    <!-- enabled 由父组件按消息位置和忙碌状态传入，旧消息可保留查询结果，提交操作只开放给可交互的表单。 -->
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
