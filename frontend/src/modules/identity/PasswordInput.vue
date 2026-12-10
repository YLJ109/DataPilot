<script setup lang="ts">
import { NInput } from 'naive-ui'

defineProps<{
  id: string
  autocomplete: 'new-password' | 'current-password'
  describedby?: string
}>()

const value = defineModel<string>({ required: true })
</script>

<template>
  <NInput
    v-model:value="value"
    type="password"
    show-password-on="click"
    size="large"
    :input-props="{
      id,
      name: 'password',
      autocomplete,
      'aria-describedby': describedby,
      required: true,
    }"
  />
</template>
