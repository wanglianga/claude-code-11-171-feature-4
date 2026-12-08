import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { resolve } from 'node:path'

// 开发期 /api 代理到本机 FastAPI；生产构建产物由后端静态托管
// 多页入口：index.html 为 React 父应用；console.html 为 171-4 轻量复核台（原生 TS，
// 独立小块产物，裁定原文不打进脚本、只在显式打开时经 API 按需获取）
export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': 'http://localhost:8000',
    },
  },
  build: {
    outDir: 'dist',
    rollupOptions: {
      input: {
        main: resolve(__dirname, 'index.html'),
        console: resolve(__dirname, 'console.html'),
      },
    },
  },
})
