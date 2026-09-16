"""Zoomable, pannable Graphviz drawing that works offline.

st.graphviz_chart shrinks wide drawings to the page width and cannot zoom (streamlit issue #3200).
Here the same DOT is rendered in the browser by viz.js (Graphviz compiled to WebAssembly) and wrapped
with svg-pan-zoom. Both libraries are vendored in app/static/vendor, so no internet is needed.
"""
import html
import json
from functools import lru_cache
from pathlib import Path

import streamlit as st

VENDOR = Path(__file__).parent / "static" / "vendor"


@lru_cache(maxsize=1)
def _scripts() -> str:
    viz = (VENDOR / "viz-global.js").read_text(encoding="utf-8")
    pan_zoom = (VENDOR / "svg-pan-zoom.min.js").read_text(encoding="utf-8")
    return f"<script>{viz}</script><script>{pan_zoom}</script>"


BUTTON = ("border:1px solid #CBD5E1;background:#FFFFFF;border-radius:8px;padding:4px 10px;margin-left:6px;"
          "font:13px 'Segoe UI',system-ui,sans-serif;color:#334155;cursor:pointer")


def show(dot: str, height: int = 720, file_name: str = "veri-haritasi", start_left: bool = False) -> None:
    """start_left: open zoomed to the drawing's height at its left edge (for long left-to-right traces)."""
    page = f"""
<div style="position:relative;height:{height}px;border:1px solid #E2E8F0;border-radius:14px;background:#FFFFFF;overflow:hidden">
  <div id="graph" style="width:100%;height:100%"></div>
  <div style="position:absolute;top:10px;right:10px;display:flex">
    <button id="zin" style="{BUTTON}" title="Yakınlaştır">+</button>
    <button id="zout" style="{BUTTON}" title="Uzaklaştır">−</button>
    <button id="fit" style="{BUTTON}" title="Tamamını göster">Sığdır</button>
    <button id="save" style="{BUTTON}" title="SVG olarak indir">SVG</button>
  </div>
  <div style="position:absolute;left:12px;bottom:8px;font:12px 'Segoe UI',system-ui,sans-serif;color:#94A3B8">
    Tekerlekle yakınlaştır · sürükleyerek kaydır · çift tık: yakınlaştır
  </div>
</div>
{_scripts()}
<script>
const target = document.getElementById("graph");
Viz.instance().then(viz => {{
  let svg;
  try {{ svg = viz.renderSVGElement({json.dumps(dot)}); }}
  catch (error) {{ target.textContent = "Çizim hatası: " + error; return; }}
  svg.setAttribute("width", "100%");
  svg.setAttribute("height", "100%");
  svg.style.cursor = "grab";
  target.appendChild(svg);
  let zoom = null;
  // A graph inside a hidden Streamlit tab has zero size; start pan-zoom only once it is visible.
  const start = () => {{
    if (target.clientWidth === 0 || target.clientHeight === 0) return;
    if (!zoom) {{
      zoom = svgPanZoom(svg, {{zoomEnabled: true, fit: true, center: true, minZoom: 0.2, maxZoom: 25,
                              zoomScaleSensitivity: 0.25, dblClickZoomEnabled: true}});
    }} else {{
      zoom.resize(); zoom.fit(); zoom.center();
    }}
    if ({json.dumps(start_left)}) fillHeightFromLeft();
  }};
  // Wide left-to-right drawings: fill the box's height and start at the raw files on the left.
  const fillHeightFromLeft = () => {{
    const sizes = zoom.getSizes();
    const drawnHeight = sizes.viewBox.height * sizes.realZoom;
    const factor = Math.min(0.92 * sizes.height / drawnHeight, 1.9);
    if (factor <= 1.15) return;
    zoom.zoom(factor);
    const after = zoom.getSizes();
    zoom.pan({{x: 16, y: (after.height - after.viewBox.height * after.realZoom) / 2}});
  }};
  new ResizeObserver(start).observe(target);
  start();
  document.getElementById("zin").onclick = () => zoom && zoom.zoomIn();
  document.getElementById("zout").onclick = () => zoom && zoom.zoomOut();
  document.getElementById("fit").onclick = () => {{ if (zoom) {{ zoom.resetZoom(); zoom.fit(); zoom.center(); }} }};
  document.getElementById("save").onclick = () => {{
    const text = new XMLSerializer().serializeToString(viz.renderSVGElement({json.dumps(dot)}));
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([text], {{type: "image/svg+xml"}}));
    link.download = {json.dumps(html.escape(file_name) + ".svg")};
    link.click();
  }};
}});
</script>"""
    st.iframe(page, height=height + 6)
