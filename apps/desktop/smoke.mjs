// No test server. Intercept exact Vite output names before any network I/O.
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { readdir, readFile } from 'node:fs/promises'

const dir = '.smoke/browser'
const assets = new Map([['/', await readFile(dir + '/index.html')]])
for (const name of await readdir(dir + '/assets')) {
  assets.set('/assets/' + name, await readFile(dir + '/assets/' + name))
}

const browser = await chromium.launch({ args:['--disable-gpu'] })
const page = await browser.newPage({ offline:true, serviceWorkers:'block', viewport:{ width:1400, height:890 } })
const errors = []
page.on('pageerror', e => { errors.push(e.message); console.error(e.message) })
const origin = 'https://fixture.invalid'
await page.route('**/*', route => {
  const url = new URL(route.request().url())
  const path = url.pathname
  if (url.origin !== origin || !assets.has(path)) {
    errors.push('Unexpected request: ' + path)
    return route.abort()
  }
  const contentType = path === '/' ? 'text/html' : path.endsWith('.css') ? 'text/css' : 'text/javascript'
  return route.fulfill({contentType, body:assets.get(path)})
})
page.setDefaultTimeout(8000)
const button = name => page.getByRole('button',{ name, exact:typeof name === 'string' })
const tab = name => page.getByRole('tab',{ name })
const see = text => page.getByText(text).first().waitFor({ state:'visible' })
const shot = name => page.screenshot({path:'.smoke/' + name + '.png', animations:'disabled'})
const nav = name => page.getByRole('navigation',{name:'Workspace'}).getByRole('button',{name}).click()
try {
  await page.goto(origin)
  await page.locator('canvas').waitFor()
  await shot('viewer')
  await page.getByLabel('Aperture',{exact:true}).selectOption('E2')
  await button('Open in graph').click()
  assert.equal(await page.locator('[data-node=E2]').getAttribute('aria-pressed'),'true')
  await page.locator('[data-node=H2]').click()
  await page.locator('[data-node=E3]').click()
  await shot('graph')
  await button('Open in viewer').click()
  assert.equal(await page.getByLabel('Aperture',{exact:true}).inputValue(), 'E3')
  await nav('Notebook')
  await shot('notes')
  await nav('Agents')
  await button(/^Arm B,/).click()
  await see('Usage unknown.')
  await shot('agents')
  await nav('Compute')
  await button(/^VPS/).click()
  await button('Simulate check').click()
  await see('Insufficient capacity')
  await shot('compute')
  assert.deepEqual(errors, [])
  console.log('PASS integrated view navigation, aperture links, missing usage and capacity deficit')
} catch (error) {
  await shot('failure')
  throw error
} finally {
  await browser.close()
}
