import { mount } from 'svelte'
import '@fontsource-variable/inter/index.css'
import '@fontsource/ibm-plex-mono/latin-400.css'
import './app.css'
import App from './Session.svelte'
mount(App, { target: document.getElementById('app')! })
