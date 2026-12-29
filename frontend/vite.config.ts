import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 开发期前端跑 5173，/api 代理到后端 8010（端口在项目约定里写死是 8010）。
// 代理后浏览器看来前端和后端同源，iframe 才能直接操作预览页面的 DOM 做定位高亮。
export default defineConfig({
  plugins: [react()],
  // mermaid 是动态 import 的大依赖：提前预构建，避免首次打开流程图页时才临时优化、
  // 触发浏览器缓存旧 hash 导致 "Failed to fetch dynamically imported module"
  optimizeDeps: {
    include: ['mermaid'],
  },
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8010',
        changeOrigin: false,
      },
      // 后端静态资源（mermaid.min.js），预览/打印页里的流程图脚本要从这拿
      '/static': {
        target: 'http://127.0.0.1:8010',
        changeOrigin: false,
      },
    },
  },
})
