import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import router from './router'
import App from './App.vue'
import AppLight from './AppLight.vue'
import './assets/styles/global.css'
import './assets/styles/theme-light.css'

// 选择应用入口：根据 localStorage 或 URL 参数
function selectAppEntry() {
  const params = new URLSearchParams(window.location.search)
  const urlTheme = params.get('theme')
  const savedTheme = localStorage.getItem('aris2-layout')
  
  // URL 参数优先级最高
  if (urlTheme === 'light') return AppLight
  if (urlTheme === 'dark') return App
  
  // 否则使用保存的偏好
  if (savedTheme === 'light') return AppLight
  
  // 默认深色主题
  return App
}

const SelectedApp = selectAppEntry()
const app = createApp(SelectedApp)

app.use(createPinia())
app.use(router)
app.use(ElementPlus)

app.mount('#app')