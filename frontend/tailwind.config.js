/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      // 页面分隔线、卡片描边等默认 1px 统一加粗，层级更清晰。
      borderWidth: {
        DEFAULT: '2px',
      },
      fontFamily: {
        sans: ['-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Microsoft YaHei', 'PingFang SC', 'Noto Sans SC', 'sans-serif'],
      },
      // 主题色：色阶由 appearance.ts 运行时根据用户选的颜色写到 CSS 变量里（默认琥珀色）
      colors: {
        brand: {
          50: 'rgb(var(--wl-brand-50) / <alpha-value>)',
          100: 'rgb(var(--wl-brand-100) / <alpha-value>)',
          200: 'rgb(var(--wl-brand-200) / <alpha-value>)',
          300: 'rgb(var(--wl-brand-300) / <alpha-value>)',
          400: 'rgb(var(--wl-brand-400) / <alpha-value>)',
          500: 'rgb(var(--wl-brand-500) / <alpha-value>)',
          600: 'rgb(var(--wl-brand-600) / <alpha-value>)',
          700: 'rgb(var(--wl-brand-700) / <alpha-value>)',
          800: 'rgb(var(--wl-brand-800) / <alpha-value>)',
          900: 'rgb(var(--wl-brand-900) / <alpha-value>)',
          950: 'rgb(var(--wl-brand-950) / <alpha-value>)',
        },
        // 中性色也走 CSS 变量：深色主题保持原来的黑灰，浅色主题翻转明暗语义。
        neutral: {
          50: 'rgb(var(--wl-neutral-50) / <alpha-value>)',
          100: 'rgb(var(--wl-neutral-100) / <alpha-value>)',
          200: 'rgb(var(--wl-neutral-200) / <alpha-value>)',
          300: 'rgb(var(--wl-neutral-300) / <alpha-value>)',
          400: 'rgb(var(--wl-neutral-400) / <alpha-value>)',
          500: 'rgb(var(--wl-neutral-500) / <alpha-value>)',
          600: 'rgb(var(--wl-neutral-600) / <alpha-value>)',
          700: 'rgb(var(--wl-neutral-700) / <alpha-value>)',
          800: 'rgb(var(--wl-neutral-800) / <alpha-value>)',
          900: 'rgb(var(--wl-neutral-900) / <alpha-value>)',
          950: 'rgb(var(--wl-neutral-950) / <alpha-value>)',
        },
        // 主要按钮颜色单独可配；on-action 是按亮度自动选出的高对比文字色。
        action: {
          50: 'rgb(var(--wl-action-50) / <alpha-value>)',
          100: 'rgb(var(--wl-action-100) / <alpha-value>)',
          200: 'rgb(var(--wl-action-200) / <alpha-value>)',
          300: 'rgb(var(--wl-action-300) / <alpha-value>)',
          400: 'rgb(var(--wl-action-400) / <alpha-value>)',
          500: 'rgb(var(--wl-action-500) / <alpha-value>)',
          600: 'rgb(var(--wl-action-600) / <alpha-value>)',
          700: 'rgb(var(--wl-action-700) / <alpha-value>)',
          800: 'rgb(var(--wl-action-800) / <alpha-value>)',
          900: 'rgb(var(--wl-action-900) / <alpha-value>)',
          950: 'rgb(var(--wl-action-950) / <alpha-value>)',
        },
        'on-action': 'rgb(var(--wl-on-action) / <alpha-value>)',
      },
    },
  },
  plugins: [],
}
