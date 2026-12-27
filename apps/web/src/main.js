import { createApp } from 'vue'
import PrimeVue from 'primevue/config'
import Aura from '@primevue/themes/aura'
import 'primeicons/primeicons.css'

import App from './App.vue'
import { installDialogEscape } from './lib/dialogEscape.js'
import { startPresence } from './lib/presence.js'
import './style.css'

const app = createApp(App)

app.use(PrimeVue, {
  theme: {
    preset: Aura,
    options: {
      darkModeSelector: '.cellml-dark',
      cssLayer: false,
    },
  },
})

app.mount('#app')
installDialogEscape()
startPresence()
