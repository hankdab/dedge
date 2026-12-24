"use strict";
const stage = document.getElementById("stage");
const left = document.getElementById("windows");
const right = document.getElementById("macos");
const connector = mountAnimatedBeam(stage,left,right,document.getElementById("beam"),4);
const side = document.getElementById("side");
const source = document.getElementById("source");
const rescue = document.getElementById("rescue");
const button = document.getElementById("demo");
const statusTitle = document.getElementById("status-title");
const statusDetail = document.getElementById("status-detail");
const directions = document.getElementById("directions");
const states = {
  idle:["未连接","先在 Windows 启用共享，再从 Mac 连接。","模拟连接"],
  connecting:["正在验证","示例：配对验证期间不接收键鼠。","验证中…"],
  paired:["已连接","示例：配对通过，可以跨屏使用键鼠。","模拟断开"],
  paused:["已暂停","示例：共享已断开，可以随时重新连接。","模拟重新连接"]
};
function render(state) {
  if (!Object.hasOwn(states,state)) state="idle";
  stage.dataset.state=state;
  stage.dataset.side=side.value;
  statusTitle.textContent=states[state][0];
  statusDetail.textContent=states[state][1];
  button.textContent=states[state][2];
  button.disabled=state==="connecting";
  const reverse=source.value==="mac";
  const macEdge=side.value==="left" ? "右缘" : "左缘";
  const winEdge=side.value==="left" ? "左缘" : "右缘";
  side.disabled=source.disabled=state==="paired" || state==="connecting";
  left.querySelector("span").textContent=reverse ? "接收键鼠" : "键鼠来源";
  right.querySelector("span").textContent=reverse ? "键鼠来源" : "接收键鼠";
  rescue.textContent=reverse ? "返回 Mac" : "返回 Windows";
  directions.textContent=state==="paired"
    ? (reverse ? '从 Mac '+macEdge+'进入 Windows，从 Windows '+winEdge+'返回 Mac。'
               : '从 Windows '+winEdge+'进入 Mac，从 Mac '+macEdge+'返回 Windows。')
    : "实际左右位置由 Windows 设置。请在两端选择同一键鼠来源。";
  requestAnimationFrame(connector.updatePath);
}
for (const control of [source,side]) {
  control.addEventListener("change",()=>render(stage.dataset.state));
}
button.addEventListener("click",()=>{
  if(stage.dataset.state==="paired") render("paused");
  else if(stage.dataset.state!=="connecting") {
    render("connecting");
    window.setTimeout(()=>render("paired"),380);
  }
});
const params=new URLSearchParams(location.search);
if(params.get("side")==="right") side.value="right";
if(params.get("source")==="mac") source.value="mac";
render(params.get("state")||"idle");
