import { mount } from 'svelte'
import Preview from './Preview.svelte'
import './app.css'
const run = JSON.parse(document.getElementById('sample')!.textContent!)
mount(Preview, { target: document.getElementById('preview')!, props: { run } })
