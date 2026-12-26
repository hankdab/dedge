const assert = require("node:assert/strict");
const os = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(process.env.LOCAL_PLAYWRIGHT_MODULE || "playwright");
(async ()=>{
 const root = path.dirname(__dirname);
 const url = pathToFileURL(path.join(root,"preview","index.html")).href;
 const browser = await chromium.launch({
  executablePath: process.env.LOCAL_CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  headless:true, chromiumSandbox:true, args:["--disable-background-networking"]
 });
 try {
  const context=await browser.newContext({viewport:{width:920,height:720},colorScheme:"light"});
  const requests=[];
  await context.route(/^https?:/i,route=>{requests.push(route.request().url());return route.abort()});
  const page=await context.newPage();
  const errors=[];page.on("pageerror",e=>errors.push(String(e)));
  await page.goto(url);
  assert.equal(await page.locator("h1 img").evaluate(el => el.complete && el.naturalWidth === 256), true);
  assert.equal(await page.locator('link[rel="icon"]').getAttribute("href"), "../assets/dedge.ico");
  assert.equal(await page.locator("h1").textContent(),"dedge");
  assert.equal(await page.locator("#status-title").textContent(),"未连接");
  assert.equal(await page.locator("#side").inputValue(),"left");
  assert.equal(await page.locator("#source").inputValue(),"windows");
  assert.equal(await page.getByRole("link",{name:/拖文件/}).getAttribute("href"),"file-crossing.html");
  await page.waitForFunction(()=>document.querySelector("#beam path").getAttribute("d")?.startsWith("M "));
  await page.screenshot({path:path.join(process.env.DEDGE_SCREENSHOTS||__dirname,"web-idle.png"),fullPage:true});
  await page.getByRole("button",{name:"模拟连接",exact:true}).focus();
  await page.keyboard.press("Enter");
  await page.waitForFunction(()=>document.querySelector("#stage").dataset.state==="paired");
  assert.equal(await page.locator("#status-title").textContent(),"已连接");
  assert.equal(await page.locator("#side").isDisabled(),true);
  assert.equal(await page.locator("#source").isDisabled(),true);
  await page.waitForFunction(()=>document.querySelector("#macos").getBoundingClientRect().left < document.querySelector("#windows").getBoundingClientRect().left && document.querySelector("#directions").textContent.includes("Mac 右缘"));
  assert.ok(await page.locator("#beam path").first().getAttribute("d"));
  await page.getByRole("button",{name:"模拟断开",exact:true}).click();
  assert.equal(await page.locator("#status-title").textContent(),"已暂停");
  assert.equal(await page.locator("#side").isDisabled(),false);
  await page.locator("#side").selectOption("right");
  await page.locator("#source").focus();
  await page.keyboard.press("m");
  assert.equal(await page.locator("#source").inputValue(),"mac");
  await page.locator("#demo").focus();
  await page.keyboard.press("Enter");
  await page.waitForFunction(()=>document.querySelector("#stage").dataset.state==="paired");
  assert.equal(await page.locator("#rescue").textContent(),"返回 Mac");
  assert.equal(await page.locator("#macos span").textContent(),"键鼠来源");
  assert.ok((await page.locator("#directions").textContent()).includes("从 Mac 左缘"));
  assert.ok(await page.evaluate(()=>document.querySelector("#windows").getBoundingClientRect().left <
                                      document.querySelector("#macos").getBoundingClientRect().left));
  await page.setViewportSize({width:390,height:780});
  await page.emulateMedia({colorScheme:"dark",reducedMotion:"reduce"});
  await page.goto(url+"?state=paired&side=left");
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),390);
  assert.equal(await page.evaluate(()=>matchMedia("(prefers-reduced-motion: reduce)").matches),true);
  await page.screenshot({path:path.join(process.env.DEDGE_SCREENSHOTS||__dirname,"web-paired-narrow-dark.png"),fullPage:true});
  await page.goto(url+"?state=paired&side=right&source=mac");
  assert.equal(await page.locator("#source").inputValue(),"mac");
  assert.equal(await page.locator("#side").inputValue(),"right");
  await page.goto(url+"?state=connecting");
  assert.equal(await page.locator(".signal").evaluate(n=>getComputedStyle(n).animationName),"none");
  assert.deepEqual(requests,[]);assert.deepEqual(errors,[]);
  console.log("Offline Chrome passed: rendering, keyboard, idle/paired/paused, reversed diagram, narrow dark, reduced motion; no HTTP(S) requests.");
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
