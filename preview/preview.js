"use strict";
const stage = document.getElementById("stage");
const left = document.getElementById("windows");
const right = document.getElementById("macos");
const connector = mountAnimatedBeam(stage,left,right,document.getElementById("beam"),4);
const side = document.getElementById("side");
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
  directions.textContent=state==="paired"
    ? (side.value==="left" ? "从 Windows 左缘进入 Mac；从 Mac 右缘返回 Windows。" : "从 Windows 右缘进入 Mac；从 Mac 左缘返回 Windows。")
    : "示意图。实际左右位置连接后读取 Windows 设置。";
  requestAnimationFrame(connector.updatePath);
}
side.addEventListener("change",()=>render(stage.dataset.state));
button.addEventListener("click",()=>{
  if(stage.dataset.state==="paired") render("paused");
  else if(stage.dataset.state!=="connecting") {
    render("connecting");
    window.setTimeout(()=>render("paired"),380);
  }
});
const params=new URLSearchParams(location.search);
if(params.get("side")==="left") side.value="left";
render(params.get("state")||"idle");
