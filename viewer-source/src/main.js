import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import store from './store'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import './styles/viewer-theme.css'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import 'ol/ol.css';

const app = createApp(App)

for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
    app.component(key, component)
}

app.use(store).use(router).use(ElementPlus).mount('#app')

// Expose store globally so that signature-panel.js can save/restore viewer state
window.__vuex_store__ = store;

// createApp(App).use(store).use(router).use(ElementPlus).mount('#app')
