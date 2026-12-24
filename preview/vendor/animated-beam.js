/* Magic UI Animated Beam — adapted from local registry magic/animated-beam.
 * Copyright (c) Magic UI. MIT. See MagicUI-LICENSE.md.
 * Retains the original quadratic path and ResizeObserver approach.
 * This DOM adapter replaces React/Motion; CSS enables one brief state cue.
 */
window.mountAnimatedBeam = function(container, from, to, svg, curvature=0) {
  const paths = svg.querySelectorAll("path");
  const updatePath = () => {
    const containerRect = container.getBoundingClientRect();
    const rectA = from.getBoundingClientRect();
    const rectB = to.getBoundingClientRect();
    const svgWidth = containerRect.width;
    const svgHeight = containerRect.height;
    svg.setAttribute("viewBox", "0 0 " + svgWidth + " " + svgHeight);
    const startX = rectA.left - containerRect.left + rectA.width / 2;
    const startY = rectA.top - containerRect.top + rectA.height / 2;
    const endX = rectB.left - containerRect.left + rectB.width / 2;
    const endY = rectB.top - containerRect.top + rectB.height / 2;
    const controlY = startY - curvature;
    const d = "M " + startX + "," + startY + " Q " + (startX + endX) / 2 + "," + controlY + " " + endX + "," + endY;
    paths.forEach(path => path.setAttribute("d", d));
  };
  const resizeObserver = new ResizeObserver(updatePath);
  resizeObserver.observe(container);
  updatePath();
  return {updatePath, dispose: () => resizeObserver.disconnect()};
};
