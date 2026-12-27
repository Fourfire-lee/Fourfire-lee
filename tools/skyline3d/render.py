#!/usr/bin/env python3
"""Render Fourfire 3D contribution skyline (static 2x RGBA PNG + 48-frame rotating GIF) via Playwright + Three.js."""
import os
import io
import math
import json
import threading
import functools
import http.server
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

TOOLS_DIR = Path(__file__).resolve().parent
LAUNCH_ARGS = [
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--ignore-gpu-blocklist",
    "--disable-dev-shm-usage",
    "--no-sandbox",
    "--disable-extensions",
]


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


def start_http_server():
    handler = functools.partial(QuietHandler, directory=str(TOOLS_DIR))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def launch_browser(p):
    explicit = os.environ.get("SKYLINE_BROWSER_PATH")
    if explicit:
        return p.chromium.launch(executable_path=explicit, headless=True, args=LAUNCH_ARGS)
    errors = []
    candidates = [
        lambda: p.chromium.launch(headless=True, args=LAUNCH_ARGS),
        lambda: p.chromium.launch(channel="msedge", headless=True, args=LAUNCH_ARGS),
        lambda: p.chromium.launch(executable_path=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", headless=True, args=LAUNCH_ARGS),
        lambda: p.chromium.launch(executable_path="/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", headless=True, args=LAUNCH_ARGS),
        lambda: p.chromium.launch(channel="chrome", headless=True, args=LAUNCH_ARGS),
    ]
    for fn in candidates:
        try:
            b = fn()
            return b
        except Exception as e:
            errors.append(str(e).splitlines()[0] if str(e) else str(e))
    raise RuntimeError("Could not launch Chromium/Edge/Chrome:\n" + "\n".join(errors))


def make_page(browser, w, h, scale, base_url, style, mode):
    ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=scale)
    page = ctx.new_page()
    js_errors = []
    page.on("pageerror", lambda e: js_errors.append(str(e)))
    page.goto(f"{base_url}/scene.html", wait_until="load", timeout=60000)
    page.wait_for_function("window.__READY === true", timeout=60000)
    page._js_errors = js_errors  # type: ignore[attr-defined]
    page._ctx = ctx  # type: ignore[attr-defined]
    return page


def build_scene(page, data, style, mode, w, h, params):
    return page.evaluate(
        "([d, o]) => window.__buildScene(d, o)",
        [data, {"styleName": style, "modeName": mode, "width": w, "height": h, "params": params}],
    )


def render_all(data, out_dir, style="tokyo", gif_frames=48):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    srv, base_url = start_http_server()
    produced = {}

    try:
        with sync_playwright() as p:
            browser = launch_browser(p)
            try:
                for mode in ("light", "dark"):
                    # 1) 2x transparent static PNG (3000x1080)
                    page_s = make_page(browser, 1500, 540, 2, base_url, style, mode)
                    build_scene(page_s, data, style, mode, 1500, 540, {"alpha": "1", "yaw": "-20", "elev": "30"})
                    png_bytes = page_s.screenshot(omit_background=True)
                    if page_s._js_errors:
                        raise RuntimeError(f"JS errors in static render: {page_s._js_errors}")
                    im = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
                    if im.getpixel((0, 0))[3] != 0:
                        raise RuntimeError(f"{style}-{mode} static PNG corner is not transparent: {im.getpixel((0,0))}")
                    alpha_ch = im.getchannel("A")
                    opaque_ratio = sum(alpha_ch.histogram()[1:]) / float(im.width * im.height)
                    if opaque_ratio < 0.03:
                        raise RuntimeError(f"{style}-{mode} static PNG looks blank (non-empty ratio {opaque_ratio:.4f})")
                    p_path = out_dir / f"skyline-{mode}.png"
                    im.save(p_path, format="PNG", optimize=True)
                    produced[str(p_path)] = p_path.stat().st_size
                    page_s._ctx.close()  # type: ignore[attr-defined]

                    # 2) Reference card at GIF size (1200x432) for fixed header/footer
                    page_ref = make_page(browser, 1200, 432, 1, base_url, style, mode)
                    ref_info = build_scene(page_ref, data, style, mode, 1200, 432, {
                        "alpha": "0", "fixed": "1", "yaw": "-20", "elev": "30", "yawMin": "-26", "yawMax": "-14",
                    })
                    if page_ref._js_errors:
                        raise RuntimeError(f"JS errors in ref render: {page_ref._js_errors}")
                    ref_img = Image.open(io.BytesIO(page_ref.screenshot(omit_background=False))).convert("RGB")
                    assert ref_img.size == (1200, 432), ref_img.size

                    # 3) 48 rotating frames via placeCamera hook (smooth sine cycle centered on -20 deg)
                    bg = hex_rgb(ref_info["bg"])
                    top_strip = ref_img.crop((0, 0, 1200, 78))
                    bot_strip = ref_img.crop((0, 432 - 28, 1200, 432))
                    bg_canvas = Image.new("RGB", (1200, 432), bg)
                    bg_canvas.paste(top_strip, (0, 0))
                    bg_canvas.paste(bot_strip, (0, 432 - 28))

                    small = []
                    for gi in range(gif_frames):
                        t = 0.5 + 0.5 * math.sin(2 * math.pi * (gi / float(gif_frames)))
                        yaw = -26 + (-14 - (-26)) * t
                        page_ref.evaluate("(y) => window.__setYaw(y)", yaw)
                        shot = page_ref.screenshot(clip={"x": 0, "y": 78, "width": 1200, "height": 432 - 106}, omit_background=False)
                        cell3d = Image.open(io.BytesIO(shot)).convert("RGB")
                        assert cell3d.size == (1200, 432 - 106), cell3d.size
                        frame = bg_canvas.copy()
                        frame.paste(cell3d, (0, 78))
                        small.append(frame.resize((1000, 360), Image.Resampling.LANCZOS))

                    if page_ref._js_errors:
                        raise RuntimeError(f"JS errors during GIF frames: {page_ref._js_errors}")

                    # Shared palette across all frames -> zero flicker
                    sample_n = 12
                    step = max(1, gif_frames // sample_n)
                    sample = Image.new("RGB", (1000, 360 * sample_n))
                    for k in range(sample_n):
                        sample.paste(small[(k * step) % gif_frames], (0, k * 360))
                    pal_img = sample.quantize(colors=256, method=Image.Quantize.MEDIANCUT)
                    qframes = [f.quantize(palette=pal_img, dither=Image.Dither.NONE) for f in small]
                    g_path = out_dir / f"skyline-{mode}.gif"
                    qframes[0].save(g_path, save_all=True, append_images=qframes[1:], duration=90, loop=0, optimize=False)
                    produced[str(g_path)] = g_path.stat().st_size
                    page_ref._ctx.close()  # type: ignore[attr-defined]
            finally:
                browser.close()
    finally:
        srv.shutdown()
        srv.server_close()

    for k, v in produced.items():
        print(f"[render] OK {Path(k).name}: {v/1024:.1f} KB")
    return produced


if __name__ == "__main__":
    cells_path = os.environ.get("CELLS_JSON", str(TOOLS_DIR / "cells.json"))
    out_dir = os.environ.get("SKYLINE_OUT_DIR", str(TOOLS_DIR.parent.parent / "assets" / "skyline3d"))
    style = os.environ.get("SKYLINE_STYLE", "tokyo")
    frames = int(os.environ.get("SKYLINE_GIF_FRAMES", "48"))
    with open(cells_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    render_all(data, out_dir, style=style, gif_frames=frames)
