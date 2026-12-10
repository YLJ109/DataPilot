export const metricOptions = [
  { label: '净销售额', value: 'net_sales' },
  { label: '销售额（扣减前）', value: 'sales' },
  { label: '订单数（按订单标识去重）', value: 'orders' },
  { label: '客单价（净销售额 / 订单数）', value: 'average_order' },
  { label: '退款金额', value: 'refunds' },
  { label: '退款金额率（退款 / 销售额）', value: 'refund_rate' },
]

export function formatValue(value: string | number | null, kind = 'net_sales') {
  if (value === null) return '不适用'
  if (kind === 'refund_rate') return `${(Number(value) * 100).toFixed(2)}%`
  const [whole = '0', fraction = ''] = String(value).split('.')
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return kind === 'orders' ? grouped : `${grouped}.${fraction.padEnd(2, '0')}`
}
