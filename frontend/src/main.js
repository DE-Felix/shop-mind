import { createApp } from 'vue'
import App from './App.vue'
import './style.css'

// index.html 提供挂载点，App.vue 管理登录和会话状态；在挂载前引入的样式对所有子组件生效。
createApp(App).mount('#app')
