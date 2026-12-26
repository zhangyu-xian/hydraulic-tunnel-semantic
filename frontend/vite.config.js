import {defineConfig} from 'vite'

// 生产环境只分发本地构建产物，开发服务器只把 API 请求转给本机 FastAPI。
export default defineConfig({
  server: {
    host: '127.0.0.1',
    proxy: {'/api': {target:'http://127.0.0.1:8765', changeOrigin:false}},
  },
  worker: {format:'es'},
  build: {
    target: 'es2020',
    assetsInlineLimit: 0,
    license: { fileName: 'licenses.md' },
    // Three.js 与 IFC 引擎独立按需加载，内含 WebAssembly 绑定，体积较大。
    chunkSizeWarningLimit: 1200,
  },
})
