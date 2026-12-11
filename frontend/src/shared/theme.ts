import type { GlobalThemeOverrides } from 'naive-ui'

/**
 * Naive UI 主题覆盖。
 * 色值与 src/shared/styles.css 中的设计变量保持一致，
 * 避免「组件库一套色、自定义样式另一套色」的漂移。
 */
const FONT =
  "'Noto Sans SC', 'Microsoft YaHei', 'PingFang SC', system-ui, -apple-system, sans-serif"

export const lightThemeOverrides: GlobalThemeOverrides = {
  common: {
    fontFamily: FONT,
    fontSize: '14px',
    fontSizeMini: '12px',
    fontSizeTiny: '12px',
    fontSizeSmall: '13px',
    fontSizeMedium: '14px',
    fontSizeLarge: '15px',
    fontSizeHuge: '16px',
    lineHeight: '1.6',

    heightMini: '24px',
    heightTiny: '28px',
    heightSmall: '30px',
    heightMedium: '36px',
    heightLarge: '44px',
    heightHuge: '48px',

    borderRadius: '10px',
    borderRadiusSmall: '8px',

    primaryColor: '#2f5fe8',
    primaryColorHover: '#2450c9',
    primaryColorPressed: '#1e42a3',
    primaryColorSuppl: '#2f5fe8',

    infoColor: '#2f5fe8',
    infoColorHover: '#2450c9',
    infoColorPressed: '#1e42a3',
    infoColorSuppl: '#2f5fe8',

    successColor: '#067647',
    successColorHover: '#05613a',
    successColorPressed: '#044d2e',
    successColorSuppl: '#067647',

    warningColor: '#b54708',
    warningColorHover: '#93370d',
    warningColorPressed: '#7a2e0e',
    warningColorSuppl: '#b54708',

    errorColor: '#d92d20',
    errorColorHover: '#b42318',
    errorColorPressed: '#912018',
    errorColorSuppl: '#d92d20',

    textColorBase: '#0f172a',
    textColor1: '#0f172a',
    textColor2: '#334155',
    textColor3: '#64748b',
    textColorDisabled: '#94a3b8',
    placeholderColor: '#94a3b8',
    placeholderColorDisabled: '#dce5f1',
    iconColor: '#64748b',
    iconColorHover: '#334155',
    iconColorPressed: '#0f172a',

    borderColor: '#dce5f1',
    dividerColor: '#eff3fa',

    modalColor: '#ffffff',
    popoverColor: '#ffffff',
    cardColor: '#ffffff',
    tableColor: '#ffffff',
    bodyColor: '#ffffff',
    tagColor: '#eef1f6',
    actionColor: '#f7faff',
    hoverColor: '#f7faff',
    pressedColor: '#eff3fa',

    boxShadow1: '0 1px 2px rgba(16, 24, 40, 0.05)',
    boxShadow2: '0 4px 12px rgba(16, 24, 40, 0.08)',
    boxShadow3: '0 16px 48px rgba(52, 82, 140, 0.12)',
  },
  Button: {
    fontWeight: '500',
    fontWeightStrong: '600',
    borderRadiusTiny: '6px',
    borderRadiusSmall: '8px',
    borderRadiusMedium: '10px',
    borderRadiusLarge: '10px',
    paddingTiny: '0 8px',
    paddingSmall: '0 10px',
    paddingMedium: '0 14px',
    paddingLarge: '0 18px',
  },
  Input: {
    borderRadius: '10px',
    border: '1px solid #dce5f1',
    borderHover: '1px solid #b3c0d1',
    borderFocus: '1px solid #2f5fe8',
    borderError: '1px solid #d92d20',
    boxShadowFocus: '0 0 0 3px rgba(47, 95, 232, 0.16)',
    paddingMedium: '0 12px',
  },
  InputNumber: {
    peers: {
      Input: {
        borderRadius: '10px',
      },
    },
  },
  Select: {
    peers: {
      InternalSelection: {
        borderRadius: '10px',
        border: '1px solid #dce5f1',
        borderHover: '1px solid #b3c0d1',
        borderFocus: '1px solid #2f5fe8',
        borderActive: '1px solid #2f5fe8',
        boxShadowFocus: '0 0 0 3px rgba(47, 95, 232, 0.16)',
        boxShadowActive: '0 0 0 3px rgba(47, 95, 232, 0.16)',
      },
    },
  },
  Card: {
    borderRadius: '18px',
    paddingMedium: '20px',
  },
  Dialog: {
    borderRadius: '18px',
    padding: '24px',
    titleFontSizeMedium: '16px',
  },
  Modal: {
    borderRadius: '18px',
  },
  Tabs: {
    tabFontWeightActive: '600',
  },
  Tag: {
    borderRadius: '999px',
    heightSmall: '20px',
    heightMedium: '24px',
  },
  Pagination: {
    itemBorderRadius: '6px',
  },
  Message: {
    borderRadius: '10px',
  },
  Alert: {
    borderRadius: '10px',
  },
  Switch: {
    railBorderRadius: '999px',
    buttonBorderRadius: '999px',
  },
}

/**
 * 暗色主题覆盖：与 naive-ui 的 darkTheme 叠加使用。
 * 仅覆盖需要与自定义 CSS 暗色变量对齐的部分，其余交给 darkTheme。
 */
export const darkThemeOverrides: GlobalThemeOverrides = {
  common: {
    fontFamily: FONT,
    fontSize: '14px',
    fontSizeMini: '12px',
    fontSizeTiny: '12px',
    fontSizeSmall: '13px',
    fontSizeMedium: '14px',
    fontSizeLarge: '15px',
    fontSizeHuge: '16px',
    lineHeight: '1.6',

    heightMini: '24px',
    heightTiny: '28px',
    heightSmall: '30px',
    heightMedium: '36px',
    heightLarge: '44px',
    heightHuge: '48px',

    borderRadius: '10px',
    borderRadiusSmall: '8px',

    primaryColor: '#5b86f0',
    primaryColorHover: '#7ba0f5',
    primaryColorPressed: '#4a72d8',
    primaryColorSuppl: '#5b86f0',

    infoColor: '#5b86f0',
    infoColorHover: '#7ba0f5',
    infoColorPressed: '#4a72d8',
    infoColorSuppl: '#5b86f0',

    successColor: '#3ecf8e',
    successColorHover: '#5fdda6',
    successColorPressed: '#2eb478',
    successColorSuppl: '#3ecf8e',

    warningColor: '#f0b44c',
    warningColorHover: '#f5c978',
    warningColorPressed: '#d99a35',
    warningColorSuppl: '#f0b44c',

    errorColor: '#f4736a',
    errorColorHover: '#f99a92',
    errorColorPressed: '#d95c54',
    errorColorSuppl: '#f4736a',

    textColorBase: '#e8eef8',
    textColor1: '#e8eef8',
    textColor2: '#c2cddd',
    textColor3: '#8b9bb4',
    textColorDisabled: '#5d6d87',
    placeholderColor: '#5d6d87',
    placeholderColorDisabled: '#3f4d63',
    iconColor: '#8b9bb4',
    iconColorHover: '#c2cddd',
    iconColorPressed: '#e8eef8',

    borderColor: '#35445e',
    dividerColor: '#1e293b',

    modalColor: '#131c2c',
    popoverColor: '#182338',
    cardColor: '#131c2c',
    tableColor: '#131c2c',
    bodyColor: '#0b1220',
    tagColor: '#182338',
    actionColor: '#162033',
    hoverColor: '#1e293b',
    pressedColor: '#26334a',

    boxShadow1: '0 1px 2px rgba(0, 0, 0, 0.4)',
    boxShadow2: '0 4px 12px rgba(0, 0, 0, 0.45)',
    boxShadow3: '0 12px 32px rgba(0, 0, 0, 0.5)',
  },
  Button: {
    fontWeight: '500',
    fontWeightStrong: '600',
    borderRadiusTiny: '6px',
    borderRadiusSmall: '8px',
    borderRadiusMedium: '10px',
    borderRadiusLarge: '10px',
  },
  Input: {
    color: '#0f1826',
    colorFocus: '#0f1826',
    border: '1px solid #35445e',
    borderHover: '1px solid #465873',
    borderFocus: '1px solid #5b86f0',
    borderError: '1px solid #f4736a',
    boxShadowFocus: '0 0 0 3px rgba(91, 134, 240, 0.22)',
  },
  Select: {
    peers: {
      InternalSelection: {
        border: '1px solid #35445e',
        borderHover: '1px solid #465873',
        borderFocus: '1px solid #5b86f0',
        borderActive: '1px solid #5b86f0',
        boxShadowFocus: '0 0 0 3px rgba(91, 134, 240, 0.22)',
        boxShadowActive: '0 0 0 3px rgba(91, 134, 240, 0.22)',
      },
    },
  },
  Card: {
    borderRadius: '18px',
    paddingMedium: '20px',
  },
  Dialog: {
    borderRadius: '18px',
    padding: '24px',
    titleFontSizeMedium: '16px',
  },
  Modal: {
    borderRadius: '18px',
  },
  Tabs: {
    tabFontWeightActive: '600',
  },
  Tag: {
    borderRadius: '999px',
    heightSmall: '20px',
    heightMedium: '24px',
  },
  Pagination: {
    itemBorderRadius: '6px',
  },
  Message: {
    borderRadius: '10px',
  },
  Alert: {
    borderRadius: '10px',
  },
  Switch: {
    railBorderRadius: '999px',
    buttonBorderRadius: '999px',
  },
}
