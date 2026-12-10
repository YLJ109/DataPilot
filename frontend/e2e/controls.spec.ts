import { test, expect } from '@playwright/test'

test('公共原生样式不会污染组件库关闭、清空与图标按钮', async ({ page }) => {
  await page.goto('/login')
  // 在真实浏览器加载相同的公共CSS与Naive UI，不伪装业务API。
  await page.evaluate(async () => {
    const vue = await import(new URL('/node_modules/.vite/deps/vue.js', location.href).href)
    const naive = await import(new URL('/node_modules/.vite/deps/naive-ui.js', location.href).href)
    const { lightThemeOverrides } = await import(
      new URL('/src/shared/theme.ts', location.href).href
    )
    const host = document.createElement('div')
    host.className = 'style-probe'
    Object.assign(host.style, {
      position: 'fixed',
      left: '24px',
      top: '24px',
      zIndex: '9999',
      width: '800px',
      background: 'white',
      padding: '24px',
    })
    document.body.append(host)
    const controls = {
      setup() {
        const notification = naive.useNotification()
        vue.onMounted(() =>
          notification.info({ title: '样式回归通知', content: '组件库关闭按钮', duration: 0 }),
        )
        return () =>
          vue.h('div', { style: { display: 'grid', gap: '16px' } }, [
            vue.h(naive.NDialog, {
              title: '样式回归确认框',
              content: '关闭不继承业务主按钮外观',
              closable: true,
            }),
            vue.h(
              naive.NAlert,
              { title: '样式回归提示', closable: true },
              { default: () => '提示关闭按钮' },
            ),
            vue.h(naive.NInput, {
              value: '清空文本',
              clearable: true,
              inputProps: { 'aria-label': '样式回归输入' },
            }),
            vue.h(naive.NSelect, {
              value: 'one',
              clearable: true,
              options: [{ label: '回归选项', value: 'one' }],
            }),
            vue.h(naive.NInputNumber, { value: 2 }),
            vue.h(
              naive.NButton,
              { size: 'small', circle: true, 'aria-label': '样式回归图标' },
              { default: () => '＋' },
            ),
            vue.h(
              'button',
              { class: 'native-button', style: { justifySelf: 'start' } },
              '原生业务按钮',
            ),
            vue.h('input', { class: 'native-control', 'aria-label': '原生业务输入' }),
          ])
      },
    }
    vue
      .createApp({
        render: () =>
          vue.h(
            naive.NConfigProvider,
            { themeOverrides: lightThemeOverrides },
            {
              default: () =>
                vue.h(naive.NNotificationProvider, null, { default: () => vue.h(controls) }),
            },
          ),
      })
      .mount(host)
  })
  const probe = page.locator('.style-probe')
  await expect(page.getByText('样式回归通知', { exact: true })).toBeVisible()
  const closes = page.locator('.style-probe .n-base-close, .n-notification .n-base-close')
  expect(await closes.count()).toBe(3)
  for (const close of await closes.all()) {
    await close.hover()
    const dimensions = await close.evaluate((element) => {
      const box = element.getBoundingClientRect()
      const css = getComputedStyle(element)
      return {
        width: box.width,
        height: box.height,
        minHeight: css.minHeight,
        background: css.backgroundColor,
      }
    })
    expect(dimensions.height).toBe(dimensions.width)
    expect(dimensions.height).toBeLessThan(30)
    expect(['0px', 'auto']).toContain(dimensions.minHeight)
    expect(dimensions.background).not.toBe('rgb(36, 80, 201)')
  }
  expect(
    await probe
      .getByRole('button', { name: '样式回归图标', exact: true })
      .evaluate((element) => element.getBoundingClientRect().height),
  ).toBe(30)
  const native = probe.getByRole('button', { name: '原生业务按钮', exact: true })
  await native.focus()
  const nativeStyle = await native.evaluate((element) => {
    const css = getComputedStyle(element)
    return { minHeight: css.minHeight, outline: css.outlineWidth, color: css.backgroundColor }
  })
  expect(nativeStyle.minHeight).toBe('36px')
  expect(nativeStyle.outline).toBe('2px')
  expect(nativeStyle.color).toBe('rgb(47, 95, 232)')
  const input = probe.getByRole('textbox', { name: '样式回归输入', exact: true })
  await input.hover()
  const clear = probe.locator('.n-input .n-base-clear')
  await clear.click()
  const clearStyle = await clear.evaluate((element) => ({
    minHeight: getComputedStyle(element).minHeight,
    padding: getComputedStyle(element).padding,
  }))
  expect(['0px', 'auto']).toContain(clearStyle.minHeight)
  expect(clearStyle.padding).toBe('0px')
  const notificationClose = page.locator('.n-notification .n-base-close')
  await notificationClose.click()
  await expect(page.getByText('样式回归通知', { exact: true })).toBeHidden()
})
