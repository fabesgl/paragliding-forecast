"""The dashboard while forecasting is suspended (collection-only mode): a plain notice, no scores, no forecast. Written over docs/index.html and docs/forecast.json
by scripts/write_suspended_page.py so no old score can be shown as current (the service worker's network-first copy is replaced; its cache is renamed, see pwa/sw.js)."""
import html
from . import render

E = html.escape
MESSAGE = "Forecasting is temporarily suspended"


def page(cfg, now_utc, local_now, last_forecast_local=None, suspended_since=None):
    upd = local_now.strftime("%-I:%M%p %a %d %b").replace("AM", "am").replace("PM", "pm")
    last = (f'<p class="note">The last forecast was published {E(last_forecast_local)}. Its scores are out of date: do not use them.</p>' if last_forecast_local else "")
    since = f" since {E(suspended_since)}" if suspended_since else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0f1722"><meta name="color-scheme" content="dark"><meta name="forecasting" content="suspended"><meta name="generated" content="{int(now_utc.timestamp())}">
<link rel="manifest" href="manifest.webmanifest"><link rel="icon" type="image/png" sizes="32x32" href="icons/favicon-32.png"><link rel="apple-touch-icon" href="icons/apple-touch-icon.png">
<meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Mystic"><meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<title>Mystic forecast: suspended</title><style>{render.CSS}</style></head><body>
<header>{render.MOUNTAIN}<div><h1>Mystic, Bright</h1><div class="mu">Checked {upd} · {cfg["launch_height_m"]} m</div></div></header>
<div class="warn" role="status"><b>{MESSAGE}{since}.</b> There is no forecast and no XC or acro score right now.</div>
<section class="cd"><div class="top"><b>What is happening</b></div>
<p class="sum">The forecast is being rebuilt. Weather data keeps being collected every day (model forecasts and the Mystic and BOM weather stations), so nothing is lost while the rules and the data behind them are made ready to test.</p>
<p class="sum">Please do not rely on this page for a flying decision. Check the live conditions and the usual forecasts instead.</p>{last}</section>
<script>if("serviceWorker"in navigator)addEventListener("load",function(){{navigator.serviceWorker.register("sw.js").catch(function(){{}})}});</script>
</body></html>"""
