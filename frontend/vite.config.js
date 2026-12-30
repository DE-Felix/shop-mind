import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// Vue 插件将 .vue 文件中的模板和脚本一起编译，开发服务器和生产构建共用这个入口。
export default defineConfig({plugins: [vue()]})
