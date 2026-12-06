#!/usr/bin/env python3
"""
Controlled latency & quality baseline benchmark for WoW AI Coach.

Measures per-step timings across:
  - text_only vs text + screenshot (1600px JPEG)
  - Google Search grounding ON vs OFF
  - thinking_level=low (Mac UI default) vs thinking_level=medium (Discord Bot default)

Logs timings & metadata ONLY to data/latency.jsonl (via server.append_latency_record).
Optionally writes an ephemeral quality-comparison summary to --report-out.
"""

import argparse
import base64
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "bridge"))

import server  # noqa: E402
import discord_bot  # noqa: E402

QUESTIONS = [
    {
        "id": "q_route",
        "kind": "search_sensitive",
        "text": (
            "Where is First Mate Fitzsimmons in Menethil Harbor and what exact item "
            "do I need to buy for The Third Fleet quest in WoW Classic?"
        ),
    },
    {
        "id": "q_class",
        "kind": "general_knowledge",
        "text": (
            "As a level 28 Frost Mage in WoW Classic, what is my best single-target "
            "questing rotation and top mana efficiency tip?"
        ),
    },
    {
        "id": "q_visual",
        "kind": "screen_dependent",
        "text": (
            "Look at my quest log and location on screen — what zone am I in "
            "and which 2 quests should I do next?"
        ),
    },
]

CONFIGS = [
    {"name": "text_only | search=ON  | low", "use_image": False, "search": True, "thinking": "low", "repeats": 3},
    {"name": "text_only | search=OFF | low", "use_image": False, "search": False, "thinking": "low", "repeats": 3},
    {"name": "text+img  | search=ON  | low", "use_image": True, "search": True, "thinking": "low", "repeats": 3},
    {"name": "text+img  | search=OFF | low", "use_image": True, "search": False, "thinking": "low", "repeats": 3},
    {"name": "text_only | search=ON  | med", "use_image": False, "search": True, "thinking": "medium", "repeats": 2},
    {"name": "text+img  | search=ON  | med", "use_image": True, "search": True, "thinking": "medium", "repeats": 2},
]


def median_and_max(vals: List[float]) -> str:
    if not vals:
        return "n/a"
    med = statistics.median(vals)
    hi = max(vals)
    return f"{med:6.0f} / {hi:6.0f} ms"


def micro_bench_local_capture(sample_img_path: Path) -> Dict[str, Any]:
    out: Dict[str, Any] = {"native_capture_runs": [], "sips_encode_runs": []}
    for _ in range(3):
        res = server.capture_screen_sync(display=1, max_dim=1600, mode="wow")
        out["native_capture_runs"].append({
            "ok": bool(res.get("ok")),
            "fallback": bool(res.get("fallback", False)),
            "bytes": int(res.get("bytes") or 0),
            "timings_ms": res.get("timingsMs") or {},
        })

    # Also measure standalone sips resize + base64 encode on a 2560px copy
    tmp_big = Path(tempfile.gettempdir()) / "wow_bench_2560.jpg"
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(sample_img_path), "-vf", "scale=2560:-2", "-q:v", "3", str(tmp_big), "-loglevel", "error"],
            check=False,
            timeout=10,
        )
        if tmp_big.exists():
            for _ in range(3):
                tmp_work = Path(tempfile.gettempdir()) / f"wow_bench_work_{time.time_ns()}.jpg"
                tmp_work.write_bytes(tmp_big.read_bytes())
                t0 = time.perf_counter()
                subprocess.run(["/usr/bin/sips", "-Z", "1600", str(tmp_work)], capture_output=True, timeout=6, check=False)
                t1 = time.perf_counter()
                raw = tmp_work.read_bytes()
                _ = base64.b64encode(raw).decode("ascii")
                t2 = time.perf_counter()
                out["sips_encode_runs"].append({
                    "sips_resize_ms": round((t1 - t0) * 1000.0, 1),
                    "base64_encode_ms": round((t2 - t1) * 1000.0, 1),
                    "total_ms": round((t2 - t0) * 1000.0, 1),
                    "bytes": len(raw),
                })
                try:
                    tmp_work.unlink()
                except OSError:
                    pass
    finally:
        try:
            if tmp_big.exists():
                tmp_big.unlink()
        except OSError:
            pass
    return out


def micro_bench_discord_typing(env: Dict[str, str]) -> List[float]:
    token = env.get("DISCORD_BOT_TOKEN", "").strip()
    solo_wh = env.get("DISCORD_WEBHOOK_SOLO", "").strip()
    if not token or not solo_wh:
        return []
    cid = discord_bot.resolve_webhook_channel_id(solo_wh)
    if not cid:
        return []
    times: List[float] = []
    for _ in range(3):
        t0 = time.perf_counter()
        discord_bot.discord_trigger_typing_sync(token, cid)
        times.append(round((time.perf_counter() - t0) * 1000.0, 1))
        time.sleep(0.3)
    return times


def run_benchmark(
    sample_img_path: Path,
    post_discord: bool,
    report_out: Optional[Path],
    repeats_override: Optional[int],
    quick: bool = False,
) -> None:
    env = server.load_env_file()
    api_key = env.get("GEMINI_API_KEY", "").strip()
    solo_webhook = env.get("DISCORD_WEBHOOK_SOLO", "").strip()
    model = env.get("DEFAULT_MODEL") or "gemini-4-hydrogen"

    if not api_key:
        print("ERROR: GEMINI_API_KEY missing in .env", file=sys.stderr)
        sys.exit(1)
    if post_discord and not solo_webhook:
        print("ERROR: DISCORD_WEBHOOK_SOLO missing in .env", file=sys.stderr)
        sys.exit(1)

    img_raw = sample_img_path.read_bytes()
    img_b64 = base64.b64encode(img_raw).decode("ascii")
    print(f"=== WoW AI Coach Baseline Benchmark ===")
    print(f"Model: {model} | Sample image: {sample_img_path.name} ({len(img_raw) // 1024} KB)")
    print(f"Discord posting: {'Solo webhook' if post_discord else 'OFF (dry-run)'}\n")

    print("1) Local capture & resize micro-benchmark...")
    cap_bench = micro_bench_local_capture(sample_img_path)
    for idx, r in enumerate(cap_bench["native_capture_runs"], 1):
        print(f"   native_capture #{idx}: ok={r['ok']} fallback={r['fallback']} bytes={r['bytes']} timings={r['timings_ms']}")
    for idx, r in enumerate(cap_bench["sips_encode_runs"], 1):
        print(f"   sips_2560->1600+b64 #{idx}: {r}")

    typing_ms_runs = micro_bench_discord_typing(env) if post_discord else []
    if typing_ms_runs:
        print(f"   discord_typing_ms (3 runs): {typing_ms_runs} (median {statistics.median(typing_ms_runs):.0f} ms)")
    print()

    active_configs = CONFIGS[:3] if quick else CONFIGS
    total_planned = sum((repeats_override or c["repeats"]) * len(QUESTIONS) for c in active_configs)
    print(f"2) Running {total_planned} controlled end-to-end requests...\n")

    all_results: List[Dict[str, Any]] = []
    quality_samples: Dict[str, Dict[str, Any]] = {}
    run_idx = 0

    for cfg in active_configs:
        repeats = repeats_override or cfg["repeats"]
        for rep in range(1, repeats + 1):
            for q in QUESTIONS:
                run_idx += 1
                trace_id = server.new_trace_id()
                t_start = time.perf_counter()

                # Simulate image base64 encode step when using image
                t_enc = time.perf_counter()
                use_img_b64 = base64.b64encode(img_raw).decode("ascii") if cfg["use_image"] else None
                img_encode_ms = round((time.perf_counter() - t_enc) * 1000.0, 1) if cfg["use_image"] else 0.0

                res = server.ask_gemini_sync(
                    api_key=api_key,
                    model=model,
                    system_extra="",
                    text_question=q["text"],
                    audio_b64=None,
                    audio_mime="audio/wav",
                    image_b64=use_img_b64,
                    enable_search=cfg["search"],
                    thinking_level=cfg["thinking"],
                    previous_interaction_id=None,
                    trace_id=trace_id,
                )

                g_timings = res.get("timingsMs") or {}
                timings: Dict[str, float] = {}
                if cfg["use_image"]:
                    timings["image_encode_ms"] = img_encode_ms
                if "gemini_api_ms" in g_timings:
                    timings["gemini_api_ms"] = g_timings["gemini_api_ms"]
                if "parse_ms" in g_timings:
                    timings["parse_ms"] = g_timings["parse_ms"]

                discord_ok = False
                attached_img = False
                if post_discord and res.get("ok"):
                    attach_b64 = use_img_b64 if (cfg["use_image"] and res.get("includeScreenshot", True)) else None
                    attached_img = bool(attach_b64)
                    d_ok, _d_msg, d_timings = server.post_to_discord_detailed_sync(
                        webhook_url=solo_webhook,
                        message=res.get("answer") or "",
                        title=f"[Bench {run_idx}/{total_planned}] {res.get('title') or q['id']}",
                        image_b64=attach_b64,
                        question=f"{cfg['name']} · {q['id']} (run {rep})",
                        player_name="Benchmark",
                        sources=res.get("sources") or [],
                    )
                    discord_ok = d_ok
                    timings.update(d_timings)

                timings["total_e2e_ms"] = round((time.perf_counter() - t_start) * 1000.0, 1)

                rec = server.append_latency_record({
                    "trace_id": trace_id,
                    "source": "benchmark",
                    "model": res.get("model") or model,
                    "thinking_level": cfg["thinking"],
                    "search_enabled": cfg["search"],
                    "search_triggered": bool(res.get("searchTriggered", False)),
                    "search_queries_count": int(res.get("searchQueriesCount") or 0),
                    "has_audio": False,
                    "audio_bytes": 0,
                    "has_image": cfg["use_image"],
                    "image_bytes": len(img_raw) if cfg["use_image"] else 0,
                    "image_attached_to_discord": attached_img,
                    "callouts_count": len(res.get("callouts") or []),
                    "discord_channel": "solo" if post_discord else "off",
                    "discord_posted": post_discord and bool(res.get("ok")),
                    "discord_ok": discord_ok,
                    "ok": bool(res.get("ok")) and (not post_discord or discord_ok),
                    "error_kind": "" if res.get("ok") else "gemini_error",
                    "usage": res.get("usage") or {},
                    "timings_ms": timings,
                })
                rec["_config"] = cfg["name"]
                rec["_qid"] = q["id"]
                rec["_qkind"] = q["kind"]
                all_results.append(rec)

                # Capture first run's answer snippet per (config, question) in ephemeral report ONLY
                sample_key = f"{cfg['name']}::{q['id']}"
                if sample_key not in quality_samples and res.get("ok"):
                    quality_samples[sample_key] = {
                        "config": cfg["name"],
                        "qid": q["id"],
                        "title": res.get("title"),
                        "answer": (res.get("answer") or "")[:600],
                        "callouts": res.get("callouts") or [],
                        "sources_count": len(res.get("sources") or []),
                        "search_triggered": bool(res.get("searchTriggered", False)),
                        "usage": res.get("usage") or {},
                        "timings_ms": timings,
                    }

                # Gentle pacing so we never trip Discord webhook rate limits
                time.sleep(0.45 if post_discord else 0.15)

    # Print summary table
    print("\n================ BASELINE SUMMARY (median / max) ================")
    header = (
        f"{'Config':30s} | {'OK':>5s} | {'Total E2E':>17s} | {'Gemini API':>17s} | "
        f"{'Discord':>17s} | {'Search%':>7s} | {'Callouts':>8s}"
    )
    print(header)
    print("-" * len(header))

    grouped_summary: Dict[str, Any] = {}
    for cfg in active_configs:
        name = cfg["name"]
        rows = [r for r in all_results if r["_config"] == name]
        ok_rows = [r for r in rows if r["ok"]]
        e2e = [r["timings_ms"].get("total_e2e_ms", 0.0) for r in ok_rows]
        gem = [r["timings_ms"].get("gemini_api_ms", 0.0) for r in ok_rows]
        disc = [r["timings_ms"].get("discord_post_ms", 0.0) for r in ok_rows if "discord_post_ms" in r["timings_ms"]]
        fired_pct = (100.0 * sum(1 for r in ok_rows if r["search_triggered"]) / len(ok_rows)) if ok_rows else 0.0
        avg_co = (sum(r["callouts_count"] for r in ok_rows) / len(ok_rows)) if ok_rows else 0.0
        print(
            f"{name:30s} | {len(ok_rows):2d}/{len(rows):2d} | "
            f"{median_and_max(e2e):>17s} | {median_and_max(gem):>17s} | "
            f"{median_and_max(disc):>17s} | {fired_pct:6.0f}% | {avg_co:8.1f}"
        )
        grouped_summary[name] = {
            "n": len(rows),
            "ok": len(ok_rows),
            "e2e_median_ms": round(statistics.median(e2e), 1) if e2e else None,
            "e2e_max_ms": round(max(e2e), 1) if e2e else None,
            "gemini_median_ms": round(statistics.median(gem), 1) if gem else None,
            "gemini_max_ms": round(max(gem), 1) if gem else None,
            "discord_median_ms": round(statistics.median(disc), 1) if disc else None,
            "discord_max_ms": round(max(disc), 1) if disc else None,
            "search_fired_pct": round(fired_pct, 1),
            "avg_callouts": round(avg_co, 2),
        }

    # Breakdown by question type at thinking=low
    print("\n--- Per-Question Breakdown (thinking=low, Gemini API median / max) ---")
    for q in QUESTIONS:
        qid = q["id"]
        print(f"\n[{qid} - {q['kind']}]")
        for cfg in active_configs[:4]:
            name = cfg["name"]
            rows = [r for r in all_results if r["_config"] == name and r["_qid"] == qid and r["ok"]]
            gem = [r["timings_ms"].get("gemini_api_ms", 0.0) for r in rows]
            fired = sum(1 for r in rows if r["search_triggered"])
            print(f"  {name:30s}: Gemini {median_and_max(gem)} | search_fired={fired}/{len(rows)}")

    if report_out:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        report_out.write_text(
            json.dumps(
                {
                    "model": model,
                    "sample_image_bytes": len(img_raw),
                    "capture_microbench": cap_bench,
                    "discord_typing_ms": typing_ms_runs,
                    "grouped_summary": grouped_summary,
                    "runs": all_results,
                    "quality_samples": quality_samples,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\nSaved full benchmark report to: {report_out}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Baseline latency benchmark for WoW AI Coach")
    parser.add_argument(
        "--image",
        type=Path,
        default=ROOT_DIR / "data" / "bench_wow_sample.jpg",
        help="Path to 1600px JPEG WoW screenshot fixture",
    )
    parser.add_argument("--no-discord", action="store_true", help="Skip real Discord webhook posts")
    parser.add_argument("--repeats", type=int, default=None, help="Override repeat count per config")
    parser.add_argument("--quick", action="store_true", help="Run only the 3 low-thinking configs")
    parser.add_argument("--report-out", type=Path, default=None, help="Path to write full JSON report")
    args = parser.parse_args()

    run_benchmark(
        sample_img_path=args.image,
        post_discord=not args.no_discord,
        report_out=args.report_out,
        repeats_override=args.repeats,
        quick=args.quick,
    )


if __name__ == "__main__":
    main()
