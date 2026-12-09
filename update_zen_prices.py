#!/usr/bin/env python3
"""
update_zen_prices.py — Fetch OpenCode Zen catalog, pricing, and Go plan; update models.json

Sources:
  Zen catalog: https://opencode.ai/zen/v1/models            (all pay-as-you-go models)
  Zen pricing: https://opencode.ai/docs/zen#pricing        (table Model/Input/Output/Cached Read)
  Go plan:     https://opencode.ai/zen/go/v1/models        (Go plan subset)
  Go pricing:  https://opencode.ai/docs/go                 (Go plan pricing table)
  Context/cost: https://models.dev/api.json                (opencode provider: context + cost)
  SWE-bench Pro: https://benchlm.ai/data/models.json       (per-model benchmarks.coding.swePro)
  Terminal-Bench: https://benchlm.ai/data/models.json      (per-model benchmarks.coding/agentic.terminalBench21 / terminalBench41)
  DeepSWE:       https://benchlm.ai/data/models.json       (per-model benchmarks.coding.deepSwe)
  Bug Hunt:      https://benchlm.ai/data/models.json       (per-model benchmarks.coding["bug-hunt-bench"],
                 with https://bughunt.productcompass.pm/data/benchmark.json filling models BenchLM lacks)
  FrontierCode 2.0: https://benchlm.ai/data/models.json    (per-model benchmarks.coding.frontierCode2)
  Primary boards: BenchLM lags the boards it aggregates, so scores BenchLM has not
                 imported are pinned in the override maps below from the boards
                 themselves: Scale AI SWE-bench Pro public
                 (labs.scale.com/leaderboard/swe_bench_pro_public), the official
                 Terminal-Bench 2.0/2.1 and 4.0/4.1 leaderboards
                 (www.tbench.ai, leaderboard-read API), Datacurve DeepSWE
                 (deepswe.datacurve.ai), Cognition FrontierCode 2.0
                 (cognition.com/frontiercode) and Artificial Analysis.

Every model in models.json carries a "plan" field: "go" for models on the Go
$10/mo plan, "zen" for Zen-only models. The web page lets you filter by plan.

Usage:
  python update_zen_prices.py                 # update prices + sync full catalog
  python update_zen_prices.py --dry-run       # show what would change
  python update_zen_prices.py --no-sync       # only update prices of existing models
  python update_zen_prices.py --verbose       # verbose output

Standard library only (urllib, re, html, json, argparse).
"""
import argparse
import calendar
import html
import json
import math
import re
import sys
import urllib.request
from pathlib import Path
from datetime import date

DEFAULT_ZEN_URL = "https://opencode.ai/docs/zen"
DEFAULT_GO_URL = "https://opencode.ai/docs/go"
DEFAULT_GO_CONSOLE_URL = "https://opencode.ai/console/go"
DEFAULT_ZEN_API_URL = "https://opencode.ai/zen/v1/models"
DEFAULT_GO_API_URL = "https://opencode.ai/zen/go/v1/models"
DEFAULT_MODELSDEV_URL = "https://models.dev/api.json"
DEFAULT_BENCHLM_URL = "https://benchlm.ai/data/models.json"
DEFAULT_OPENROUTER_URL = "https://openrouter.ai/api/v1/models"
# Ranked top-20 slice of the Programming category — the only part of that
# category the API exposes. Used by check_openrouter_coverage, not for syncing.
DEFAULT_OPENROUTER_CATEGORY_URL = "https://openrouter.ai/api/v1/models?category=programming"
DEFAULT_MODELS_PATH = Path(__file__).with_name("models.json")

# Display-name overrides for models where the registry name is awkward.
DISPLAY_NAME = {
    "claude-fable-5": "Claude Fable 5", "claude-opus-5": "Claude Opus 5",
    "claude-opus-4-8": "Claude Opus 4.8", "claude-opus-4-7": "Claude Opus 4.7",
    "claude-opus-4-6": "Claude Opus 4.6", "claude-opus-4-5": "Claude Opus 4.5",
    "claude-sonnet-5": "Claude Sonnet 5", "claude-sonnet-4-6": "Claude Sonnet 4.6",
    "claude-sonnet-4-5": "Claude Sonnet 4.5", "claude-sonnet-4": "Claude Sonnet 4",
    "claude-haiku-4-5": "Claude Haiku 4.5",
    "gemini-3.6-flash": "Gemini 3.6 Flash", "gemini-3.7-flash": "Gemini 3.7 Flash",
    "gemini-3.5-flash-lite": "Gemini 3.5 Flash Lite", "gemini-3.5-flash": "Gemini 3.5 Flash",
    "gemini-3.1-pro": "Gemini 3.1 Pro", "gemini-3-flash": "Gemini 3 Flash",
    "gpt-5.6-sol": "GPT 5.6 Sol", "gpt-5.6-terra": "GPT 5.6 Terra",
    "gpt-5.5": "GPT 5.5", "gpt-5.5-pro": "GPT 5.5 Pro",
    "gpt-5.4": "GPT 5.4", "gpt-5.4-pro": "GPT 5.4 Pro",
    "gpt-5.4-mini": "GPT 5.4 Mini", "gpt-5.4-nano": "GPT 5.4 Nano",
    "gpt-5.3-codex-spark": "GPT 5.3 Codex Spark", "gpt-5.3-codex": "GPT 5.3 Codex",
    "gpt-5.2": "GPT 5.2", "gpt-5.2-codex": "GPT 5.2 Codex",
    "gpt-5.1": "GPT 5.1", "gpt-5.1-codex-max": "GPT 5.1 Codex Max",
    "gpt-5.1-codex": "GPT 5.1 Codex", "gpt-5.1-codex-mini": "GPT 5.1 Codex Mini",
    "gpt-5": "GPT 5", "gpt-5-codex": "GPT 5 Codex", "gpt-5-nano": "GPT 5 Nano",
    "grok-build-0.1": "Grok Build 0.1", "grok-4.6": "Grok 4.6",
    "muse-spark-1.2": "Muse Spark 1.2",
    "big-pickle": "Big Pickle", "deepseek-v4-flash-free": "DeepSeek V4 Flash Free",
    "muse-spark-1.2-contributor-free": "Muse Spark 1.2 Contributor Free",
    "mimo-v2.5-free": "MiMo-V2.5 Free", "hy3-free": "Hy3 Free",
    "nemotron-3-ultra-free": "Nemotron 3 Ultra Free",
    "nemotron-3.5-lightning-free": "Nemotron 3.5 Lightning Free",
    "laguna-s-2.1-free": "Laguna S 2.1 Free",
    "ling-3.0-flash-fin-free": "Ling 3.0 Flash Fin Free",
    "gpt-5.6-luna": "GPT 5.6 Luna", "grok-4.5": "Grok 4.5",
    "deepseek-v4-pro": "DeepSeek V4 Pro", "deepseek-v4-flash": "DeepSeek V4 Flash",
    "deepseek-v4.1-flash": "DeepSeek V4.1 Flash 1017", "deepseek-v4.1-flash-free": "DeepSeek V4.1 Flash 1017 Free",
    "deepseek-flash": "DeepSeek Flash",
    "deepseek-v4-flash-vision-exp": "DeepSeek V4 Flash Vision Exp",
    "glm-5.3-flash": "GLM-5.3-Flash", "glm-5.3": "GLM-5.3", "glm-5.2": "GLM-5.2", "glm-5.1": "GLM-5.1", "glm-5": "GLM-5",
    "minimax-m3.1-flash": "MiniMax M3.1 Flash", "minimax-m3.1-flash-free": "MiniMax M3.1 Flash Free",
    "minimax-m3": "MiniMax M3", "minimax-m2.7": "MiniMax M2.7", "minimax-m2.5": "MiniMax M2.5",
    "kimi-k3": "Kimi K3", "kimi-k2.7-code": "Kimi K2.7 Code", "kimi-k2.6": "Kimi K2.6",
    "kimi-k2.5": "Kimi K2.5", "qwen3.6-plus": "Qwen3.6 Plus", "qwen3.5-plus": "Qwen3.5 Plus",
    "qwen3.7-max": "Qwen3.7 Max", "qwen3.7-plus": "Qwen3.7 Plus", "qwen3.8-max": "Qwen3.8 Max", "qwen3.8-flash": "Qwen3.8 Flash",
    "mimo-v2-pro": "MiMo-V2 Pro", "mimo-v2-omni": "MiMo-V2 Omni",
    "mimo-v2.5-pro": "MiMo-V2.5-Pro", "mimo-v2.5": "MiMo-V2.5",
    "hy3": "Hy3", "hy3-preview": "Hy3 Preview",
    "muse-spark-1.2-contributor": "Muse Spark 1.2 Contributor",
    "ox-alpha-free": "Ox Alpha Free", "x-preview-f-free": "Ox Alpha Free",
    "longcat-2.0": "LongCat-2.0",
    "gpt-6-astra": "GPT 6 Astra", "muse-spark-1.3": "Muse Spark 1.3", "omen-alpha": "Omen Alpha",
}

# Known model-card links (HF if a card exists, else BenchLM specs, else manufacturer;
# stealth models with no real model-info page link to their notes anchor, which the page
# resolves against docs/notes.html — the "#..." values below are cross-page anchors).
KNOWN_URLS = {
    # open weights -> Hugging Face
    "deepseek-v4-flash": "https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash",
    "deepseek-v4-flash-vision-exp": "https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash",
    "deepseek-v4-pro": "https://huggingface.co/deepseek-ai/DeepSeek-V4-Pro",
    "glm-5": "https://huggingface.co/zai-org/GLM-5",
    "glm-5.1": "https://huggingface.co/zai-org/GLM-5.1",
    "glm-5.2": "https://huggingface.co/zai-org/GLM-5.2",
    "glm-5.3-flash": "https://huggingface.co/zai-org/GLM-5.3-Flash",
    "kimi-k2.5": "https://huggingface.co/moonshotai/Kimi-K2.5",
    "kimi-k2.6": "https://huggingface.co/moonshotai/Kimi-K2.6",
    "kimi-k2.7-code": "https://huggingface.co/moonshotai/Kimi-K2.7-Code",
    "kimi-k3": "https://huggingface.co/moonshotai/Kimi-K3",
    "longcat-2.0": "https://huggingface.co/meituan-longcat/LongCat-2.0",
    "minimax-m2.5": "https://huggingface.co/MiniMaxAI/MiniMax-M2.5",
    "minimax-m2.7": "https://huggingface.co/MiniMaxAI/MiniMax-M2.7",
    "minimax-m3": "https://huggingface.co/MiniMaxAI/MiniMax-M3",
    "mimo-v2.5": "https://huggingface.co/XiaomiMiMo/MiMo-V2.5",
    "mimo-v2.5-pro": "https://huggingface.co/XiaomiMiMo/MiMo-V2.5-Pro",
    "hy3": "https://huggingface.co/tencent/HY3",
    "hy3-preview": "https://huggingface.co/tencent/HY3-Preview",
    "qwen3.6-plus": "https://huggingface.co/Qwen/Qwen3.6-27B",
    "qwen3.8-max": "https://huggingface.co/Qwen/Qwen3.8-2.4T-A95B",
    # Qwen4 Max has no HF card yet (Qwen/Qwen4-Max 401s, no Qwen4 repos) -> BenchLM specs
    "qwen4-max": "https://benchlm.ai/models/qwen4-max",
    "qwen3.8-flash": "https://huggingface.co/Qwen/Qwen3.8-Flash-Next",
    "laguna-s-2.1-free": "https://huggingface.co/poolside/Laguna-S-2.1",
    # free variants -> same model card
    "deepseek-v4-flash-free": "https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash",
    "mimo-v2.5-free": "https://huggingface.co/XiaomiMiMo/MiMo-V2.5",
    "hy3-free": "https://huggingface.co/tencent/HY3",
    "glm-5.3-flash-free": "https://huggingface.co/zai-org/GLM-5.3-Flash",
    "deepseek-v4.1-flash": "https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash",
    "deepseek-v4.1-flash-free": "https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash",
    "deepseek-v4.1-flash-ultra-fast": "https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash",
    # Xiaomi publishes the Flash weights only as -RL / -MOPD repos (no plain MiMo-V2.6-Flash repo)
    "mimo-v2.6-flash-free": "https://huggingface.co/XiaomiMiMo/MiMo-V2.6-Flash-RL",
    "nemotron-3.5-super-vl-free": "https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Super-VL-120B-A12B-BF16",
    "flint-40b-free": "https://huggingface.co/RecursiveSI/flint",
    # Beam Free = Reflection AI's Beam 1.0 (models.dev family "beam", release 2026-10-05,
    # listed on opencode.ai/data/reflection as Beam 1.0 501B A23B)
    "beam-free": "https://huggingface.co/reflection/Beam-1.0-501B-A23B",
    "longcat-2.5-free": "https://huggingface.co/meituan-longcat/LongCat-2.5",
    # Inkling 2 Small is proprietary (no HF card) -> BenchLM specs
    "inkling-2-small-free": "https://benchlm.ai/models/inkling-2-small",
    # proprietary/closed -> manufacturer page
    "grok-4.5": "https://docs.x.ai/developers/models/grok-4.5",
    "glm-5.3": "https://docs.z.ai/guides/llm/glm-5.3",
    "gpt-5.6-luna": "https://developers.openai.com/api/docs/models/gpt-5.6-luna",
    "gpt-5": "https://developers.openai.com/api/docs/models",
    "gpt-5-codex": "https://developers.openai.com/api/docs/models",
    "gpt-5.1-codex-mini": "https://developers.openai.com/api/docs/models",
    "muse-spark-1.2-contributor": "https://developer.meta.com/ai/models/muse-spark/",
    "muse-spark-1.2-contributor-free": "https://developer.meta.com/ai/models/muse-spark/",
    "muse-spark-1.3-contributor": "https://developer.meta.com/ai/models/muse-spark/",
    "muse-spark-1.3-contributor-free": "https://developer.meta.com/ai/models/muse-spark/",
    "qwen3.7-max": "https://qwen.ai/blog?id=qwen3.7",
    "qwen3.7-plus": "https://qwen.ai/blog?id=qwen3.7-plus",
    "qwen3.5-plus": "https://qwen.ai/blog?id=qwen3.5-plus",
    "mimo-v2-pro": "https://mimo.xiaomi.com/mimo-v2-pro",
    "mimo-v2-omni": "https://mimo.xiaomi.com/mimo-v2-omni",
    "ox-alpha-free": "https://openrouter.ai/stealth/ox-alpha",
    "claude-sonnet-4": "https://www.anthropic.com/claude",
    "big-pickle": "#big-pickle-note",
    # Omen Alpha (Go-only stealth, Sep 2026, vendor unconfirmed) has no HF card /
    # BenchLM page / mfg page, so it links to its stealth-notes entry like Big Pickle.
    "omen-alpha": "#omen-alpha-note",
    # closed models -> BenchLM specs
    "gpt-6-astra": "https://benchlm.ai/models/gpt-6-astra",
    "muse-spark-1.3": "https://benchlm.ai/models/muse-spark-1-3",
    "claude-fable-5": "https://benchlm.ai/models/claude-fable-5",
    "claude-fable-5-1": "https://benchlm.ai/models/claude-fable-5-1",
    "claude-opus-5": "https://benchlm.ai/models/claude-opus-5",
    "claude-opus-4-8": "https://benchlm.ai/models/claude-opus-4-8",
    "claude-opus-4-7": "https://benchlm.ai/models/claude-opus-4-7",
    "claude-opus-4-6": "https://benchlm.ai/models/claude-opus-4-6",
    "claude-opus-4-5": "https://benchlm.ai/models/claude-opus-4-5",
    "claude-sonnet-5": "https://benchlm.ai/models/claude-sonnet-5",
    "claude-sonnet-4-6": "https://benchlm.ai/models/claude-sonnet-4-6",
    "claude-sonnet-4-5": "https://benchlm.ai/models/claude-sonnet-4-5",
    "claude-haiku-4-5": "https://benchlm.ai/models/claude-haiku-4-5",
    "gemini-3.7-flash": "https://benchlm.ai/models/gemini-3.7-flash",
    "gemini-3.8-flash": "https://benchlm.ai/models/gemini-3-8-flash",
    "gemini-3.6-flash": "https://benchlm.ai/models/gemini-3-6-flash",
    "gemini-3.5-flash": "https://benchlm.ai/models/gemini-3-5-flash",
    "gemini-3.5-flash-lite": "https://benchlm.ai/models/gemini-3.5-flash-lite",
    "gemini-3.1-pro": "https://benchlm.ai/models/gemini-3-1-pro",
    "gemini-3-flash": "https://benchlm.ai/models/gemini-3-flash",
    "gpt-5.6-sol": "https://benchlm.ai/models/gpt-5.6-sol",
    "gpt-5.6-terra": "https://benchlm.ai/models/gpt-5.6-terra",
    "gpt-5.5": "https://benchlm.ai/models/gpt-5.5",
    "gpt-5.5-pro": "https://benchlm.ai/models/gpt-5.5-pro",
    "gpt-5.4": "https://benchlm.ai/models/gpt-5.4",
    "gpt-5.4-pro": "https://benchlm.ai/models/gpt-5.4-pro",
    "gpt-5.4-mini": "https://benchlm.ai/models/gpt-5.4-mini",
    "gpt-5.4-nano": "https://benchlm.ai/models/gpt-5.4-nano",
    "gpt-5.3-codex": "https://benchlm.ai/models/gpt-5.3-codex",
    "gpt-5.3-codex-spark": "https://benchlm.ai/models/gpt-5.3-codex-spark",
    "gpt-5.2": "https://benchlm.ai/models/gpt-5.2",
    "gpt-5.2-codex": "https://benchlm.ai/models/gpt-5.2-codex",
    "gpt-5.1": "https://benchlm.ai/models/gpt-5.1",
    "gpt-5.1-codex": "https://benchlm.ai/models/gpt-5.1-codex",
    "gpt-5.1-codex-max": "https://benchlm.ai/models/gpt-5.1-codex-max",
    "gpt-5-nano": "https://benchlm.ai/models/gpt-5-nano",
    "grok-4.6": "https://benchlm.ai/models/grok-4.6",
    "grok-build-0.1": "https://benchlm.ai/models/grok-build-0.1",
    "muse-spark-1.2": "https://benchlm.ai/models/muse-spark-1-2",
    "nemotron-3-ultra-free": "https://benchlm.ai/models/nemotron-3-ultra",
    "nemotron-3.5-lightning-free": "https://benchlm.ai/models/nemotron-3-5-lightning-30b-a3b-nvfp4",
    # Ling 3.0 Flash Fin: finance fine-tune; weights not on HF yet (API-only launch
    # 2026-08-27) -> BenchLM spec profile per the fallback chain.
    "ling-3.0-flash-fin-free": "https://benchlm.ai/models/ling-3-0-flash-fin",
    # Hy4 / Hy4 preview: Tencent publishes the preview weights as tencent/Hy4-preview
    # (tencent/Hy4 itself 401s; cf. HY3 200).
    "hy4": "https://huggingface.co/tencent/Hy4-preview",
    "hy4-preview": "https://huggingface.co/tencent/Hy4-preview",
    # open weights released after the original map
    "kimi-k3.1-pro": "https://huggingface.co/moonshotai/Kimi-K3.1-Pro",
    "minimax-m3.1-flash": "https://huggingface.co/MiniMaxAI/MiniMax-M3.1-Flash",
    "minimax-m3.1-flash-free": "https://huggingface.co/MiniMaxAI/MiniMax-M3.1-Flash",
    # Xiaomi publishes the Pro/Flash weights only as -RL / -MOPD repos (no plain repo)
    "mimo-v2.6-pro": "https://huggingface.co/XiaomiMiMo/MiMo-V2.6-Pro-RL",
    "mimo-v2.6-flash": "https://huggingface.co/XiaomiMiMo/MiMo-V2.6-Flash-RL",
    "ling-3.1-flash-free": "https://huggingface.co/inclusionAI/Ling-3.1-flash",
    "longcat-2.5-preview-free": "https://huggingface.co/meituan-longcat/LongCat-2.5",
    # DeepSeek renamed its small tier to `deepseek-flash` (= DeepSeek-V4.1-Flash)
    "deepseek-flash": "https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash",
    # newest closed models -> BenchLM specs
    "claude-fable-5-2": "https://benchlm.ai/models/claude-fable-5-2",
    "claude-opus-5-5": "https://benchlm.ai/models/claude-opus-5-5",
    # legacy backup listing of the same model
    "claude-opus-5-5-backup": "https://benchlm.ai/models/claude-opus-5-5",
    "claude-sonnet-5-5": "https://benchlm.ai/models/claude-sonnet-5-5",
    "claude-haiku-5-5": "https://benchlm.ai/models/claude-haiku-5-5",
    "gemini-4-carbon": "https://benchlm.ai/models/gemini-4-carbon",
    "gemini-4-argon": "https://benchlm.ai/models/gemini-4-argon",
    "gemini-4-argon-contributor": "https://benchlm.ai/models/gemini-4-argon",
    "gemini-4-hydrogen": "https://benchlm.ai/models/gemini-4-hydrogen",
    "gpt-6-sol": "https://benchlm.ai/models/gpt-6-sol",
    "gpt-6.1-sol": "https://benchlm.ai/models/gpt-6-1-sol",
    "gpt-6-luna": "https://benchlm.ai/models/gpt-6-luna",
    "mistral-large-4": "https://benchlm.ai/models/mistral-large-4",
    "step-5-preview": "https://benchlm.ai/models/step-5-preview",
    "step-5-preview-free": "https://benchlm.ai/models/step-5-preview",
    "grok-4.7": "https://docs.x.ai/developers/models/grok-4.7",
    # Meta's Muse line publishes per-model pages under developer.meta.com
    "muse-ember-1.0": "https://developer.meta.com/ai/models/muse-ember/",
    "muse-wonder": "https://developer.meta.com/ai/models/muse-wonder/",
    "muse-wonder-1.0": "https://developer.meta.com/ai/models/muse-wonder/",
    # revealed stealth codenames -> the model they turned out to be
    "cat-jam-free": "https://huggingface.co/reflection/Beam-1.0-501B-A23B",   # Reflection AI Beam
    "crouton-alpha-free": "https://developer.meta.com/ai/models/muse-ember/",  # Meta Muse Ember
    "fledge-alpha-free": "https://benchlm.ai/models/inkling-2-small",          # Thinking Machines Inkling 2 Small
    "ll-alpha-free": "https://huggingface.co/RecursiveSI/flint",               # Recursive Flint
    "space-bunny": "https://huggingface.co/MiniMaxAI/MiniMax-M3.1-Flash",      # MiniMax M3.1 Flash
    "space-bunny-free": "https://huggingface.co/MiniMaxAI/MiniMax-M3.1-Flash",
    # still-anonymous / retired stealth codenames -> the stealth-model tracker
    "iceman-free": "https://artificialwatch.com/stealth-models",
    "iceman-contributor-free": "https://artificialwatch.com/stealth-models",
    "exo-free": "https://artificialwatch.com/stealth-models",
    "pulse-alpha-free": "https://artificialwatch.com/stealth-models",
    "union-alpha": "https://artificialwatch.com/stealth-models",
    "union-alpha-free": "https://artificialwatch.com/stealth-models",
    "jev-1.13": "https://artificialwatch.com/stealth-models",
    "jev-1.13-free": "https://artificialwatch.com/stealth-models",
    # catalog test entry (no model page anywhere) -> the Zen catalog it appears in
    "test": "https://opencode.ai/docs/zen",
}

# OpenCode model name -> BenchLM slug for SWE-bench Pro lookups where the
# display name doesn't map cleanly to the BenchLM model slug.
BENCH_SLUG_OVERRIDES = {
    "Claude Fable 5": "claude-fable",
    "DeepSeek V4 Flash": "deepseek-v4-flash-0731",
    "DeepSeek V4 Pro": "deepseek-v4-pro-0813",
    "Muse Spark 1.2": "muse-spark-1-2",
    "Muse Spark 1.2 Contributor": "muse-spark-1-2",
    "Muse Spark 1.2 Contributor Free": "muse-spark-1-2",
    "Muse Spark 1.3": "muse-spark-1-3",
    "GPT 6 Astra": "gpt-6-astra",
    "Muse Spark 1.3 Contributor": "muse-spark-1-3",
    "MiMo-V2 Omni": "mimo-v2-omni",
    "MiMo-V2 Pro": "mimo-v2-pro",
    "MiMo-V2.5": "mimo-v2-5",
    "MiMo-V2.5-Pro": "mimo-v2-5-pro",
    "Qwen3.5 Plus": "qwen3-5-plus",
    "Qwen3.6 Plus": "qwen3-6-plus",
    "Qwen3.8 Max": "qwen3-8-max",
    "Qwen3.8 Flash": "qwen3-8-flash-next",
    "LongCat-2.0": "longcat-2-0",
    "Grok Build 0.1": "grok-build-0-1",
    "MiniMax M2.5": "minimax-m2-5",
    "GLM-5.3-Flash": "glm-5-3-flash",
    "GLM-5.3": "glm-5-3",
    "Laguna S 2.1 Free": "laguna-s-2-1",
    "Nemotron 3 Ultra Free": "nemotron-3-ultra",
    "Nemotron 3.5 Lightning Free": "nemotron-3-5-lightning-30b-a3b-nvfp4",
    "Gemini 3.5 Flash Lite": "gemini-3-5-flash-lite",
    "Gemini 4 Argon Contributor": "gemini-4-argon",
    "GPT 5.6 Sol": "gpt-5-6-sol",
    "GPT 5.6 Terra": "gpt-5-6-terra",
    "GPT 5.6 Luna": "gpt-5-6-luna",
    # BenchLM labels the current build "DeepSeek V4.1 Flash 1017" (the name the
    # Zen/Go catalogs use too); the undated keys stay as aliases for older rows.
    "DeepSeek V4.1 Flash 1017": "deepseek-v4-1-flash",
    "DeepSeek V4.1 Flash": "deepseek-v4-1-flash",
    "Deepseek V4.1 Flash": "deepseek-v4-1-flash",
    # free variants with no paid twin row: same model, look up the base BenchLM slug
    "MiMo-V2.6-Flash Free": "mimo-v2-6-flash",
    "Nemotron 3.5 Super VL Free": "nemotron-3-5-super-vl-120b-a12b",
    "Inkling 2 Small Free": "inkling-2-small",
    "Beam Free": "reflection-beam",
    "LongCat 2.5 Free": "longcat-2-5",
    "Ling 3.1 Flash Free": "ling-3-1-flash",
    "Muse Ember 1.0": "muse-ember",
    # BenchLM files Amazon's model as "amazon-ergo", without the version.
    "Amazon Ergo 1.0": "amazon-ergo",
    # OpenRouter :free rows (bare display name doesn't match the BenchLM model name)
    "MiniMax M3 Free": "minimax-m3",
    "Inkling Free": "inkling",
    # Rows whose OpenRouter display name differs from BenchLM's by a hyphen or a
    # "Free" suffix (BenchLM carries the base model's scores under its own name).
    "ERNIE-5.5-Flash-Preview Free": "ernie-5-5-flash-preview",
    "Particle-1 Free": "particle-1",
}

def normalize(name: str) -> str:
    return re.sub(r'[^a-z0-9]', '', (name or '').lower())

def id_from_name(name: str) -> str:
    s = name.strip().lower()
    s = re.sub(r'\s+', '-', s)
    s = re.sub(r'[^a-z0-9.-]', '', s)
    s = re.sub(r'-+', '-', s)
    return s

# Reverse of DISPLAY_NAME: a row's display name back to its catalog id. Needed
# wherever a row is matched to the catalogs by name, because a display name may
# carry a build label the catalog id does not ("DeepSeek V4.1 Flash 1017" ->
# deepseek-v4.1-flash), and id_from_name() would invent an id that no provider
# lists — which would flag the row (N.A.).
# A name whose own id_from_name() already yields its catalog id keeps that id
# (so a name shared by two ids, such as Ox Alpha Free, resolves to the catalog
# one rather than to its alias); any other name maps to the id that declares it.
NAME_TO_ID = {normalize(n): i for i, n in DISPLAY_NAME.items()}
NAME_TO_ID.update({normalize(n): i for i, n in DISPLAY_NAME.items()
                   if id_from_name(n) == i})

def catalog_id_for(name: str) -> str:
    """The catalog id a row's display name refers to."""
    return NAME_TO_ID.get(normalize(name)) or id_from_name(name)

def display_from_id(model_id: str) -> str:
    if model_id in DISPLAY_NAME:
        return DISPLAY_NAME[model_id]
    parts = model_id.split("-")
    out = []
    for p in parts:
        if re.match(r'^\d', p):
            out.append(p.upper() if len(p) <= 2 else p)
        elif p in ("v2", "v4"):
            out.append(p.upper())
        else:
            out.append(p.capitalize())
    return (
        " ".join(out)
        .replace("Mimo", "MiMo")
        .replace("Deepseek", "DeepSeek")
        .replace("Minimax", "MiniMax")
        .replace("Glm", "GLM")
        .replace("Gpt", "GPT")
    )

def parse_price(s: str):
    s = s.strip()
    if s.lower() == "free":
        return 0
    if s in ("-", "—", ""):
        return None
    s = s.replace("$", "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None

def fetch_html(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (update_zen_prices.py)"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")

def fetch_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (update_zen_prices.py)"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())

def strip_tags(s):
    return html.unescape(re.sub(r'<[^>]+>', '', s)).strip()

def price_cell(s):
    """Text of a pricing cell; discounted cells ("<del>$1.36</del> $0.68") keep the current price."""
    return strip_tags(re.sub(r'<del>.*?</del>', '', s, flags=re.DOTALL))

# An above-threshold context tier in a pricing row's name: "(> 512K tokens)",
# "(over 200K)", "(≥ 1M tokens)". Such a row prices only the context above that
# threshold, so it must never overwrite the model's headline rate (which used to
# happen for any threshold not starting with "2", e.g. MiniMax M3's "> 512K" and
# Claude Haiku 5.5's "> 100K"). Base tiers (≤, <, "up to") are kept.
TIER_SURCHARGE = re.compile(r'(?:>=|>|≥|over|above|beyond)\s*\d', re.IGNORECASE)

def extract_pricing_table(html_text: str, is_go: bool = False):
    """Parse pricing table. Zen: 5 cols, Go: 6 cols (sixth = Usage / Monthly limit)."""
    if is_go:
        m = re.search(
            r'<table><thead><tr><th>Model</th><th>Input</th><th>Output</th><th>Cached Read</th><th>Cached Write</th><th>[^<]*</th></tr></thead><tbody>(.*?)</tbody></table>',
            html_text, re.DOTALL)
        if not m:
            m = re.search(r'<th>Model</th>.*?<th>Cached Write</th><th>[^<]*</th>.*?<tbody>(.*?)</tbody>', html_text, re.DOTALL)
            if not m:
                # The Go docs page dropped its token-price table (prices are now "the same
                # as Zen" and live in models.dev); reconcile falls back to Zen/models.dev.
                print("Warning: Go pricing table not found; using Zen/models.dev prices",
                      file=sys.stderr)
                return {}
        tbody = m.group(1)
        rows = re.findall(r'<tr><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td></tr>', tbody, re.DOTALL)
    else:
        m = re.search(
            r'<table><thead><tr><th>Model</th><th>Input</th><th>Output</th><th>Cached Read</th><th>Cached Write</th></tr></thead><tbody>(.*?)</tbody></table>',
            html_text, re.DOTALL)
        if not m:
            m = re.search(r'<th>Model</th>.*?<th>Cached Read</th>.*?<tbody>(.*?)</tbody>', html_text, re.DOTALL)
            if not m:
                raise ValueError("Zen pricing table not found")
        tbody = m.group(1)
        rows = re.findall(r'<tr><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td></tr>', tbody, re.DOTALL)

    pricing = {}
    for row in rows:
        model = strip_tags(row[0])
        base = model.split("(")[0].strip()
        if not model:
            continue
        # Peak/Off-Peak and context-tier rows list the same model more than once
        # and all strip to one base name, so the last row written would win.
        # Keep the headline rate: the Off-Peak row, and the base context tier
        # ("≤ 512K tokens") rather than the surcharge above it ("> 512K tokens").
        if ("Peak" in model and "Off-Peak" not in model) or TIER_SURCHARGE.search(model):
            continue
        pricing[normalize(base)] = (parse_price(price_cell(row[1])), parse_price(price_cell(row[2])), parse_price(price_cell(row[3])))
    return pricing

def extract_go_usage(html_text: str):
    """Parse Go pricing table Usage / Monthly limit column (dollars included). Returns dict normalize -> dollars."""
    m = re.search(
        r'<table><thead><tr><th>Model</th><th>Input</th><th>Output</th><th>Cached Read</th><th>Cached Write</th><th>[^<]*</th></tr></thead><tbody>(.*?)</tbody></table>',
        html_text, re.DOTALL)
    if not m:
        m = re.search(r'<th>Model</th>.*?<th>Cached Write</th><th>[^<]*</th>.*?<tbody>(.*?)</tbody>', html_text, re.DOTALL)
        if not m:
            return {}
    tbody = m.group(1)
    rows = re.findall(r'<tr><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td></tr>', tbody, re.DOTALL)
    usage = {}
    for row in rows:
        model = strip_tags(row[0])
        base = model.split("(")[0].strip()
        if not model:
            continue
        if ("Peak" in model and "Off-Peak" not in model) or "> 2" in model:
            continue
        usage[normalize(base)] = parse_price(strip_tags(row[5]))
    return usage

def extract_go_console_usage(html_text: str):
    """Monthly limit ($, Go plan) per model from the console Go page (opencode.ai/console/go).
    Returns dict normalize(display name) -> dollars; {} if the page layout is not recognised."""
    usage = {}
    for chunk in html_text.split('data-layer="model-row"')[1:]:
        name = re.search(r'data-layer="model-name"[^>]*title="([^"]+)"', chunk)
        lim = re.search(r'data-layer="usage".*?Go:\s*\$([\d,.]+)', chunk, re.DOTALL)
        if name and lim:
            usage[normalize(html.unescape(name.group(1)))] = parse_price(lim.group(1))
    return usage

def fmt_ctx(n):
    if not n:
        return "1M"
    if n >= 1000000:
        m = n / 1000000
        if abs(m - round(m)) < 0.001 or n == 1048576:
            return f"{round(m)}M"
        return f"{m:.2f}".rstrip('0').rstrip('.') + "M"
    return f"{round(n / 1000)}K"

# Verified context overrides (authoritative), take precedence over models.dev.
CONTEXT_OVERRIDES = {
    "glm-5": "203K", "glm-5.1": "203K", "glm-5.2": "1M", "glm-5.3": "1M", "glm-5.3-flash": "1M",
    "hy3": "256K", "hy3-preview": "256K",
    "kimi-k2.5": "256K", "kimi-k2.6": "262K", "kimi-k2.7-code": "262K", "kimi-k3": "1M",
    "minimax-m2.5": "200K", "minimax-m2.7": "205K", "minimax-m3": "1M",
    "qwen3.5-plus": "1M", "qwen3.6-plus": "1M", "qwen3.7-max": "1M",
    "qwen3.7-plus": "1M", "qwen3.8-max": "1M", "qwen3.8-flash": "1M", "qwen4-max": "1M",
    "longcat-2.0": "1M", "mimo-v2.5": "1M", "mimo-v2.5-pro": "1M",
    "mimo-v2-pro": "1M", "mimo-v2-omni": "1M",
    "muse-spark-1.2-contributor": "1M", "ox-alpha-free": "1M",
    "deepseek-v4-flash-vision-exp": "1M",
    "ling-3.0-flash-fin-free": "262K",
    "gpt-5.6-luna": "1.05M", "grok-4.5": "500K",
    "omen-alpha": "500K",  # models.dev opencode-go entry: limit.context 500000 (third-party dirs agree; some testers report coherent answers past 850K — see stealth notes)
    "deepseek-v4-pro": "1M", "deepseek-v4-flash": "1M",
}

# Verified parameter count overrides (total parameters). Values are display strings (e.g. "744B", "1.6T").
# Sources: official model cards / HF repos. MoE models list total params (active params in docs).
# GPT/Claude/Gemini/Grok families: vendors do not disclose; estimates from independent analyses
# — GPT: cbowdon.github.io/posts/gpt-params (635B/18B regression) + cometapi.com 2-5T
# — Claude: Musk leak via eu.36kr.com p376067 / unexcitedneurons throughput 1.5-2T (Sonnet 1T / Opus 5T / Fable 10T)
# — Gemini: industry estimates (MLJourney Gemini Ultra ~100B+, Pro ~60-100B, Flash ~20-40B scaled to Gemini3)
# — Grok: datastudios.org Grok4 1.7T, 36kr Grok4.2 0.5T, Grok5 6T — treated as best-effort.
PARAM_OVERRIDES = {
    "deepseek-v4-flash": "284B",
    "deepseek-v4-flash-free": "284B",
    "deepseek-v4-flash-vision-exp": "284B",
    "deepseek-v4-pro": "1.6T",
    "glm-5": "744B",
    "glm-5.1": "744B",
    "glm-5.2": "744B",
    "glm-5.3": "744B",
    "glm-5.3-flash": "320B",
    "kimi-k2.5": "1T",
    "kimi-k2.6": "1T",
    "kimi-k2.7-code": "1T",
    "kimi-k3": "2.8T",
    "longcat-2.0": "1.6T",
    "mimo-v2.5": "310B",
    "mimo-v2.5-free": "310B",
    "ling-3.0-flash-fin-free": "124B",  # finance fine-tune of Ling 3.0 Flash, retains its 124B-total / 5.1B-active MoE (InclusionAI launch notes via BenchLM/Benchable)
    "mimo-v2.5-pro": "1.02T",
    "mimo-v2-pro": "1T",
    "mimo-v2-omni": "1T",
    "hy3": "295B",
    "hy3-preview": "295B",
    "hy3-free": "295B",
    "hy4-preview": "770B",
    "laguna-s-2.1-free": "118B",
    "minimax-m2.5": "230B",
    "minimax-m2.7": "230B",
    "minimax-m3": "428B",
    # HF safetensors totals (huggingface.co/api/models/<repo>), the same basis as kimi-k3 / mimo-v2.5-pro.
    "hy4": "770B?",  # final tencent/Hy4 repo 401s; assumed equal to Hy4-preview
    "kimi-k3.1-pro": "2.8T",  # moonshotai/Kimi-K3.1-Pro: 2.78T
    "mimo-v2.6-flash": "309B",  # as mimo-v2.6-flash-free
    "mimo-v2.6-pro": "1.02T",  # XiaomiMiMo/MiMo-V2.6-Pro-RL: 1.024T
    "minimax-m3.1-flash": "220B",  # MiniMaxAI/MiniMax-M3.1-Flash: 220.5B
    "minimax-m3.1-flash-free": "220B",
    "inkling-2-small-free": "594B",  # thinkingmachines/Inkling-2-Small: 594B
    "step-5-preview": "600B",  # StepFun: 600B-total / 27B-active MoE (BenchLM model page)
    "step-5-preview-free": "600B",
    "qwen3.5-plus": "397B",
    "qwen3.6-plus": "27B",
    "qwen3.7-max": "1T",
    "qwen3.7-plus": "1T",
    "qwen3.8-max": "2.4T",
    "qwen3.8-flash": "125B",
    "muse-spark-1.2": "405B",
    "muse-spark-1.2-contributor": "405B",
    "muse-spark-1.2-contributor-free": "405B",
    "nemotron-3-ultra-free": "550B",
    "nemotron-3.5-lightning-free": "30B",
    "nemotron-3.5-super-vl-free": "120B",  # NVIDIA-Nemotron-3.5-Super-VL-120B-A12B (HF)
    "glm-5.3-flash-free": "320B",
    # HF safetensors "Model size" reads 763B: a 552B MoE backbone plus DeepSeek's
    # Engram conditional memory (196B, sparsely accessed by token lookup) and the
    # rest; 8B activated per token on prefill, 16B on decode. OpenRouter's catalog
    # description quotes the 552B backbone alone, so the two figures differ by what
    # they count, not by disagreeing — this column is total parameters.
    "deepseek-v4.1-flash": "763B",
    "deepseek-v4.1-flash-free": "763B",
    "deepseek-v4.1-flash-ultra-fast": "763B",
    "amazon-ergo-1.0": "1.1T",  # matches its OpenRouter twin
    "mimo-v2.6-flash-free": "309B",  # 309B total / 15B active MoE (Xiaomi; HF safetensors 310.8B incl. MTP layers)
    "flint-40b-free": "40B",  # RecursiveSI/flint card: 39.8B total / ~2.5B active
    "beam-free": "501B",  # Reflection Beam 1.0 501B-A23B
    "longcat-2.5-free": "1.6T",  # meituan-longcat/LongCat-2.5 card: 1.6T total / ~48B active
    "gpt-5": "635B",
    "gpt-5-codex": "635B",
    "gpt-5-nano": "18B",
    "gpt-5.1": "635B",
    "gpt-5.1-codex": "635B",
    "gpt-5.1-codex-max": "800B",
    "gpt-5.1-codex-mini": "30B",
    "gpt-5.2": "635B",
    "gpt-5.2-codex": "635B",
    "gpt-5.3-codex": "635B",
    "gpt-5.3-codex-spark": "300B",
    "gpt-5.4": "635B",
    "gpt-5.4-mini": "85B",
    "gpt-5.4-nano": "18B",
    "gpt-5.4-pro": "1.2T",
    "gpt-5.5": "635B",
    "gpt-5.5-pro": "1.2T",
    "gpt-5.6-luna": "85B",
    "gpt-5.6-sol": "635B",
    "gpt-5.6-terra": "635B",
    "claude-fable-5": "10T",
    "claude-opus-5": "5T",
    "claude-opus-4-8": "2T",
    "claude-opus-4-7": "2T",
    "claude-opus-4-6": "1.5T",
    "claude-opus-4-5": "1.5T",
    "claude-sonnet-5": "1T",
    "claude-sonnet-4-6": "1T",
    "claude-sonnet-4-5": "1T",
    "claude-sonnet-4": "1T",
    "claude-haiku-4-5": "100B",
    "gemini-3-flash": "400B",
    "gemini-3.1-pro": "1T",
    "gemini-3.5-flash": "400B",
    "gemini-3.5-flash-lite": "100B",
    "gemini-3.6-flash": "500B",
    "gemini-3.7-flash": "600B",
    "grok-4.5": "1.7T",
    "grok-4.6": "1.7T",
    "grok-build-0.1": "500B",
    "big-pickle": "357B?",  # inferred from the (unconfirmed) GLM-4.6 identification
    "ox-alpha-free": "500B",
    # Below are best-effort or undisclosed; null means unknown (rendered as —)
}

# OpenRouter programming-category models. The UI's Programming category
# (https://openrouter.ai/models?categories=programming, 47 models) is computed
# client-side; OPENROUTER_DISPLAY lists the verified subset (31 rendered from the
# filtered UI + 5 from the API's narrower ?category=programming list). Each gets
# its own row named "<Display> (OpenRouter)" because OpenRouter's pricing and
# context can differ from the Zen/Go twins. Params mirror the Zen/Go twins.
OPENROUTER_DISPLAY = {
    "anthropic/claude-opus-5": "Claude Opus 5",
    "anthropic/claude-sonnet-5": "Claude Sonnet 5",
    "anthropic/claude-fable-5": "Claude Fable 5",
    "anthropic/claude-fable-5.2": "Claude Fable 5.2",
    "anthropic/claude-haiku-5.5": "Claude Haiku 5.5",
    "anthropic/claude-opus-5.5": "Claude Opus 5.5",
    "anthropic/claude-sonnet-5.5": "Claude Sonnet 5.5",
    "deepseek/deepseek-v4-flash": "DeepSeek V4 Flash",
    "deepseek/deepseek-v4-flash-0731": "DeepSeek V4 Flash 0731",
    "deepseek/deepseek-v4-flash-vision-exp": "DeepSeek V4 Flash Vision Exp",
    # Same name as the Zen/Go rows, so the three are twins (cross_copy_benchmarks
    # keeps their scores identical). The undated deepseek/deepseek-v4.1-flash is
    # the earlier September build and deliberately gets no row.
    "deepseek/deepseek-v4.1-flash-1017": "DeepSeek V4.1 Flash 1017",
    "deepseek/deepseek-v4-pro": "DeepSeek V4 Pro",
    "deepseek/deepseek-v4-pro-0813": "DeepSeek V4 Pro 0813",
    "google/gemini-3.6-flash": "Gemini 3.6 Flash",
    "google/gemini-3.7-flash": "Gemini 3.7 Flash",
    "google/gemini-3.8-flash": "Gemini 3.8 Flash",
    "google/gemini-4-argon": "Gemini 4 Argon",
    "google/gemini-4-carbon": "Gemini 4 Carbon",
    "google/gemini-4-neon": "Gemini 4 Neon",
    "meta/muse-spark-1.2-contributor": "Muse Spark 1.2 Contributor",
    "meta/muse-ember": "Muse Ember",
    "meta/muse-spark-1.3-contributor": "Muse Spark 1.3 Contributor",
    "meta/muse-wonder": "Muse Wonder",
    "minimax/minimax-m3": "MiniMax M3",
    "minimax/minimax-m3:free": "MiniMax M3 Free",
    "minimax/minimax-m3.1-flash": "MiniMax M3.1 Flash",
    "moonshotai/kimi-k2.7-code": "Kimi K2.7 Code",
    "moonshotai/kimi-k3": "Kimi K3",
    "moonshotai/kimi-k3.1-pro": "Kimi K3.1 Pro",
    "nvidia/nemotron-3-ultra-550b-a55b:free": "Nemotron 3 Ultra Free",
    "nvidia/nemotron-3.5-lightning:free": "Nemotron 3.5 Lightning Free",
    "nvidia/nemotron-3.5-super-vl:free": "Nemotron 3.5 Super VL Free",
    "openai/gpt-5.6-luna": "GPT 5.6 Luna",
    "openai/gpt-5.6-luna-pro": "GPT 5.6 Luna Pro",
    "openai/gpt-5.6-sol": "GPT 5.6 Sol",
    "openai/gpt-5.6-terra": "GPT 5.6 Terra",
    "openai/gpt-6-astra": "GPT 6 Astra",
    "openai/gpt-6-luna": "GPT-6 Luna",
    "openai/gpt-6.1-sol": "GPT-6.1 Sol",
    "openai/gpt-6.1-terra": "GPT-6.1 Terra",
    "openai/gpt-6.2-astra": "GPT-6.2 Astra",
    "openai/gpt-6.2-sol": "GPT-6.2 Sol",
    "poolside/laguna-s-2.1:free": "Laguna S 2.1 Free",
    "qwen/qwen3.7-flash": "Qwen3.7 Flash",
    "qwen/qwen3.8-27b": "Qwen3.8 27B",
    "qwen/qwen3.8-flash": "Qwen3.8 Flash",
    "qwen/qwen3.8-max": "Qwen3.8 Max",
    # Qwen4 Max (2026-11-16): same bare name as the Go row, so the two are twins.
    "qwen/qwen4-max": "Qwen4 Max",
    "thinkingmachines/inkling:free": "Inkling Free",
    "thinkingmachines/inkling-2-small:free": "Inkling 2 Small Free",
    "tencent/hy3": "Hy3",
    "tencent/hy4-preview": "Hy4 Preview",
    "tencent/hy4": "Hy4",
    # Hy4 flash (2026-11-16): the paid OpenRouter tier. Its Go row is the free
    # twin "Hy4 flash Free", which the page's canonicalModel() groups with it in
    # Best Price per Model; BenchLM has no params or benchmark scores for it yet.
    "tencent/hy4-flash": "Hy4 flash",
    "upstage/solar-pro4": "Solar Pro 4",
    "upstage/solar-mini4": "Solar Mini 4",
    "xiaomi/mimo-v2.5": "MiMo-V2.5",
    "xiaomi/mimo-v2.6-flash": "MiMo V2.6 Flash",
    "xiaomi/mimo-v2.6-pro": "MiMo V2.6 Pro",
    "x-ai/grok-4.5": "Grok 4.5",
    "x-ai/grok-4.6": "Grok 4.6",
    "x-ai/grok-4.7": "Grok 4.7",
    "z-ai/glm-5.2": "GLM-5.2",
    "z-ai/glm-5.3": "GLM-5.3",
    "z-ai/glm-5.3-flash": "GLM-5.3-Flash",
    "z-ai/glm-5.3-flashx": "GLM 5.3 FlashX",
    "z-ai/glm-5.4": "GLM-5.4",
    "amazon/ergo-1.0": "Amazon Ergo 1.0",
    "baidu/ernie-5.5-flash-preview:free": "ERNIE-5.5-Flash-Preview Free",
    "particle-ai/particle-1:free": "Particle-1 Free",
    "stepfun/step-5-preview": "Step 5 Preview",
}

OPENROUTER_PARAMS = {
    "anthropic/claude-opus-5": "5T",
    "stepfun/step-5-preview": "600B",
    "tencent/hy4": "770B?",
    "moonshotai/kimi-k3.1-pro": "2.8T",
    "xiaomi/mimo-v2.6-flash": "309B",
    "xiaomi/mimo-v2.6-pro": "1.02T",
    "minimax/minimax-m3.1-flash": "220B",
    "thinkingmachines/inkling:free": "952B",  # thinkingmachines/Inkling: 952B
    "thinkingmachines/inkling-2-small:free": "594B",
    "anthropic/claude-sonnet-5": "1T",
    "anthropic/claude-fable-5": "10T",
    "deepseek/deepseek-v4-flash": "284B",
    "deepseek/deepseek-v4-flash-0731": "284B",
    "deepseek/deepseek-v4-flash-vision-exp": "284B",
    "deepseek/deepseek-v4.1-flash-1017": "763B",
    "deepseek/deepseek-v4-pro": "1.6T",
    "deepseek/deepseek-v4-pro-0813": "1.6T",
    "google/gemini-3.6-flash": "500B",
    "google/gemini-3.7-flash": "600B",
    "meta/muse-spark-1.2-contributor": "405B",
    "minimax/minimax-m3": "428B",
    "minimax/minimax-m3:free": "428B",
    "moonshotai/kimi-k2.7-code": "1T",
    "moonshotai/kimi-k3": "2.8T",
    "nvidia/nemotron-3-ultra-550b-a55b:free": "550B",
    "nvidia/nemotron-3.5-lightning:free": "30B",
    "nvidia/nemotron-3.5-super-vl:free": "120B",
    "openai/gpt-5.6-luna": "85B",
    "openai/gpt-5.6-sol": "635B",
    "openai/gpt-5.6-terra": "635B",
    "poolside/laguna-s-2.1:free": "118B",
    "qwen/qwen3.8-27b": "27B",
    "qwen/qwen3.8-flash": "125B",
    "qwen/qwen3.8-max": "2.4T",
    "tencent/hy3": "295B",
    "tencent/hy4-preview": "770B",
    "xiaomi/mimo-v2.5": "310B",
    "x-ai/grok-4.5": "1.7T",
    "x-ai/grok-4.6": "1.7T",
    "z-ai/glm-5.2": "744B",
    "z-ai/glm-5.3": "744B",
    "z-ai/glm-5.3-flash": "320B",
    "amazon/ergo-1.0": "1.1T",  # 1.1T total / 55B active, per OpenRouter
}

# OpenRouter's own `hugging_face_id` is unusable for some ids, so its rows'
# model link is pinned here:
#  - tencent/Hy4 401s (Tencent publishes only the preview weights:
#    tencent/Hy4-preview, tencent/Hy4-preview-FP8), so that row links to the
#    same target KNOWN_URLS gives the Zen/Go Hy4 rows.
#  - baidu/ERNIE-5.5-Flash-Preview 401s and has no public repo; the only
#    published Baidu card, baidu/ERNIE-5.5-Flash-Base(-BF16), is the
#    end-of-pre-training checkpoint "before any mid- or post-training", i.e. not
#    this preview build, so the row falls back to its OpenRouter page rather
#    than attribute the Base weights to it.
OPENROUTER_HF_OVERRIDES = {
    "tencent/hy4": "https://huggingface.co/tencent/Hy4-preview",
    "baidu/ernie-5.5-flash-preview:free": "https://openrouter.ai/baidu/ernie-5.5-flash-preview",
}

# AA Coding Index for OpenRouter programming rows, from OpenRouter's benchmarks
# API (https://openrouter.ai/api/v1/benchmarks, source "artificial-analysis",
# matched permaslug = model id + build date). That endpoint requires auth, so
# these are applied as a curated snapshot rather than fetched by daily runs.
# Models without a published AA coding index (Hy3, Hy4 Preview, Claude Fable 5,
# DeepSeek V4 Flash Vision Exp, Muse Spark 1.2 Contributor, GPT 5.6 Luna Pro,
# Laguna S 2.1, Qwen3.7 Flash, Qwen3.8 Flash) stay null.
# Programming-category ids that deliberately get NO row, with the reason.
# check_openrouter_coverage stays quiet about these, so its warning keeps
# meaning something; delete an entry and the next run flags that id again.
OPENROUTER_EXCLUDED = {
    "deepseek/deepseek-v4.1-flash":
        "pre-1017 September build: BENCH_SLUG_OVERRIDES' undated alias would hand "
        "it the 1017 build's scores (Bug Hunt 39.1 vs its own 21.7) and "
        "canonical_id would merge it into the 1017 rank",
}

def check_openrouter_coverage(cat_models):
    """Return [(id, name)] of Programming-category models OPENROUTER_DISPLAY misses.

    OPENROUTER_DISPLAY is an allowlist: sync_openrouter silently drops every
    catalog id absent from it, so the map grows only by hand and nothing reported
    when it fell behind — it sat untouched from 2026-09-01 to 2026-11-15 while 28
    category models arrived, and the hand-maintained coverage count in AGENTS.md
    drifted with the same blind spot.

    This cannot be a complete check. OpenRouter's UI computes the category
    client-side and virtualizes the list, and the API exposes only a ranked
    top-20 slice (`?category=`; `?categories=` is ignored), so a full sweep still
    means scrolling the page. Anything unmapped within that slice is a certain
    gap, which is enough for a daily tripwire: it would have caught 13 of the 28.
    """
    missing = []
    for m in cat_models:
        oid = m.get("id", "")
        if oid.startswith("~") or ":batch" in oid:
            continue  # alias and batch variants never get their own row
        if oid in OPENROUTER_DISPLAY or oid in OPENROUTER_EXCLUDED:
            continue
        missing.append((oid, (m.get("name") or oid).split(": ", 1)[-1]))
    return missing

OPENROUTER_CODING_INDEX = {
    "anthropic/claude-opus-5": 78,
    "anthropic/claude-sonnet-5": 71.5,
    "deepseek/deepseek-v4-flash": 56.2,
    "deepseek/deepseek-v4-flash-0731": 69.1,
    "deepseek/deepseek-v4-pro": 59.4,
    "deepseek/deepseek-v4-pro-0813": 68.8,
    "google/gemini-3.6-flash": 69.2,
    "google/gemini-3.7-flash": 76.1,
    "minimax/minimax-m3": 58.6,
    "minimax/minimax-m3:free": 58.6,
    "moonshotai/kimi-k2.7-code": 60.8,
    "moonshotai/kimi-k3": 76.2,
    "nvidia/nemotron-3-ultra-550b-a55b:free": 49.3,
    "nvidia/nemotron-3.5-lightning:free": 26.8,
    "openai/gpt-5.6-luna": 71.4,
    "openai/gpt-5.6-sol": 77.4,
    "openai/gpt-5.6-terra": 76.7,
    "qwen/qwen3.8-27b": 68.1,
    "qwen/qwen3.8-max": 71.8,
    "thinkingmachines/inkling:free": 52.1,
    "upstage/solar-pro4": 52.7,
    "x-ai/grok-4.5": 72.4,
    "x-ai/grok-4.6": 76.8,
    "xiaomi/mimo-v2.5": 56.8,
    "z-ai/glm-5.2": 68.8,
    "z-ai/glm-5.3": 74.8,
    "z-ai/glm-5.3-flash": 71.5,
}

def or_display_name(or_id, or_name):
    """Base display name for an OpenRouter row (the (OpenRouter) badge is added by the page)."""
    base = OPENROUTER_DISPLAY.get(or_id)
    if base is None:
        base = or_name.split(": ", 1)[-1]  # strip "Vendor: " prefix
    return base

def sync_openrouter(models, or_models, dry_run=False, today=None):
    """Add/update rows for OpenRouter's programming-category models (plan 'openrouter').

    Pricing/context come from OpenRouter's catalog and can differ from the same
    model's Zen/Go pricing, so every OpenRouter model gets its own row (the page
    marks them with an (OpenRouter) badge). Rows are never removed (same
    retention policy). Legacy rows named '<Display> (OpenRouter)' are renamed to
    the bare display name on sync.
    """
    if today is None:
        today = date.today()
    by_name = {}
    for m in models:
        if m.get("plan") == "openrouter":
            by_name[normalize(m["name"])] = m
    added = []
    changed = []
    for om in or_models:
        oid = om.get("id", "")
        if oid not in OPENROUTER_DISPLAY:
            continue  # only curated Programming-category models get rows
        name = or_display_name(oid, om.get("name") or oid)
        price = om.get("pricing", {}) or {}
        def per_million(v, default=None):
            if v is None or v == "":
                return default
            try:
                val = float(v)
                return round(val * 1_000_000, 6) if val >= 0 else default
            except (TypeError, ValueError):
                return default
        in_cost = per_million(price.get("prompt"), default=0)
        out_cost = per_million(price.get("completion"), default=0)
        cache_default = 0 if (in_cost == 0 and out_cost == 0) else None
        row_data = {
            "params": OPENROUTER_PARAMS.get(oid),
            "context": fmt_ctx(om.get("context_length")),
            "inputCost": in_cost,
            "outputCost": out_cost,
            "cachedReadCost": per_million(price.get("input_cache_read"), default=cache_default),
            "plan": "openrouter",
            "codingIndex": OPENROUTER_CODING_INDEX.get(oid),
        }
        hf = om.get("hugging_face_id")
        new_url = OPENROUTER_HF_OVERRIDES.get(oid) or (
            f"https://huggingface.co/{hf}" if hf else f"https://openrouter.ai/{oid.split(':')[0]}"
        )
        row_data["hfUrl"] = new_url
        existing = by_name.get(normalize(name)) or by_name.get(normalize(name + " (OpenRouter)"))
        if existing is not None and existing.get("name") != name:
            changed.append((existing.get("name"), {"name": name}))
            if not dry_run:
                existing["name"] = name
                by_name[normalize(name)] = existing
        if existing is None:
            row = {"name": name, "rank": None, "codingIndex": None, "swePro": None, "bugHunt": None,
                   "frontierCode2": None, "terminalBench2": None, "terminalBench4": None, "deepSwe": None}
            row.update(row_data)
            _insert_after(row, "addedOn", today.isoformat(), "hfUrl")
            added.append((name, oid))
            if not dry_run:
                models.append(row)
                by_name[normalize(name)] = row
        else:
            updates = {}
            for k, v in row_data.items():
                if v is None:
                    continue
                if existing.get(k) != v:
                    updates[k] = v
            if updates:
                changed.append((name, updates))
                if not dry_run:
                    for k, v in updates.items():
                        existing[k] = v
    if not dry_run:
        models.sort(key=lambda x: x["name"].lower())
    return added, changed

def build_desired(zen_ids, go_ids, md, mdgo=None):
    """Return dict id -> row data for the full union of Zen + Go models."""
    go_set = set(go_ids)
    zen_set = set(zen_ids)
    desired = {}
    for i in list(zen_ids) + list(go_ids):
        if i in desired:
            continue
        if i == "x-preview-f-free" and "ox-alpha-free" in go_set:
            continue  # same model as Go Ox Alpha Free
        nid = normalize(i)
        # Go-only models have no `opencode` entry; fall back to `opencode-go`
        # so their context/cost come from models.dev instead of defaults.
        m = md.get(i, {}) or md.get(nid, {}) or (mdgo or {}).get(i, {})
        cost = m.get("cost", {})
        plan = "go" if i in go_set else "zen"
        # pricing handled later by the caller via tables; here just defaults
        desired[i] = {
            "id": i,
            "name": DISPLAY_NAME.get(i, m.get("name") or display_from_id(i)),
            "plan": plan,
            "alsoOnZen": plan == "go" and i in zen_set,
            "inputCost": cost.get("input"),
            "outputCost": cost.get("output"),
            "cachedReadCost": cost.get("cache_read"),
            "context": CONTEXT_OVERRIDES.get(i) or fmt_ctx((m.get("limit") or {}).get("context")),
            "params": PARAM_OVERRIDES.get(i) or PARAM_OVERRIDES.get(nid),
        }
    return desired

def backfill_known_urls(models, dry_run=False):
    """Fill `hfUrl` from KNOWN_URLS for rows that are no longer in a catalog.

    reconcile() only maintains rows still listed in the Zen/Go catalogs, so rows
    flagged N.A. (or whose catalog id changed) would otherwise never gain a
    model-info link. Matching uses the normalized catalog id or display name and
    never overwrites an existing link.
    """
    known = {normalize(k): v for k, v in KNOWN_URLS.items()}
    changed = []
    for m in models:
        if m.get("plan") == "openrouter" or m.get("hfUrl"):
            continue
        name = m.get("name", "")
        url = known.get(normalize(catalog_id_for(name))) or known.get(normalize(name))
        if not url:
            continue
        changed.append(("hfUrl", name, None, url))
        if not dry_run:
            _insert_after(m, "hfUrl", url, "addedOn")
    return changed

def _base_cost(prov, mid):
    """A model's headline per-1M cost in one models.dev provider, or None.

    Only the base rate: `tiers` / `context_over_200k` surcharges are ignored, so
    a model that merely bills more above some context size is not mistaken for
    one the two plans price differently.
    """
    cost = ((prov or {}).get(mid) or {}).get("cost") or {}
    got = tuple(cost.get(k) for k in ("input", "output", "cache_read"))
    return None if all(v is None for v in got) else got

def split_plan_ids(desired, md, mdgo, models):
    """Catalog ids that need one row per plan instead of a single (Go · Zen) row.

    A model in both catalogs normally gets one row at the Go price, badged
    (Go · Zen). That hides the real cost when the two plans price it
    differently — Zen pay-as-you-go charges DeepSeek V4 Pro $1.74/$3.48 against
    Go's $0.66/$1.98 — so such a model gets a `go` row and a `zen` row, each
    carrying its own plan's price.

    Divergence is read from models.dev's per-provider cost (`opencode` vs
    `opencode-go`), which is one unambiguous figure per id, NOT from the docs
    pricing tables: those list a model's context tiers as separate rows whose
    names normalize to the same key (MiniMax M3 "≤ 512K" / "> 512K"), so the
    tier price can shadow the base rate and fake a divergence.

    The split is sticky: once both rows exist they stay split even if the prices
    converge later, because dropping one would strand it (no further price
    updates, and never flagged N.A.). A model that merely moves from Zen to Go,
    which has only the one row, is unaffected.
    """
    rows_by_plan = {}
    for m in models:
        if m.get("plan") == "openrouter":
            continue
        for k in {normalize(catalog_id_for(m["name"])), normalize(m["name"])}:
            rows_by_plan.setdefault(k, set()).add(m.get("plan"))

    out = set()
    for i, d in desired.items():
        if d["plan"] != "go" or not d.get("alsoOnZen"):
            continue
        nid, disp_norm = normalize(i), normalize(d["name"])
        plans = rows_by_plan.get(nid, set()) | rows_by_plan.get(disp_norm, set())
        zc, gc = _base_cost(md, i), _base_cost(mdgo, i)
        if (zc and gc and zc != gc) or {"go", "zen"} <= plans:
            out.add(i)
    return out

def split_row_ids(models):
    """Normalized catalog ids that have both a `go` and a `zen` row.

    Derived from the rows themselves rather than from the catalogs, so it also
    holds under --no-sync. Availability is checked per plan for these ids (see
    apply_na_flags): a model that leaves Zen but stays on Go must flag only its
    Zen row.
    """
    plans = {}
    for m in models:
        if m.get("plan") in ("go", "zen"):
            plans.setdefault(normalize(catalog_id_for(m["name"])), set()).add(m["plan"])
    return {i for i, p in plans.items() if {"go", "zen"} <= p}

def reconcile(data, desired, zen_pricing, go_pricing, go_usage, md, mdgo=None, dry_run=False, today=None):
    """Add/update models to match the desired catalog.

    Models that leave the catalog are NEVER removed — they stay listed and
    get flagged `na` (Not Available) by apply_na_flags (see main()).

    Ids in split_plan_ids() contribute two rows (one per plan) rather than one;
    rows are matched to their own plan first, so the pair stays stable across
    runs, and a model whose plan merely changed is still updated in place.
    """
    models = data.setdefault("models", [])
    by_id = {}
    for m in models:
        if m.get("plan") == "openrouter":
            continue  # separate identity space; synced by name in sync_openrouter
        for k in {normalize(catalog_id_for(m["name"])), normalize(m["name"])}:
            by_id.setdefault(k, []).append(m)

    if today is None:
        today = date.today()
    added = []
    changed = []

    # One spec per row to write: split ids yield a `go` and a `zen` spec.
    split_ids = split_plan_ids(desired, md, mdgo, models)
    had_row = {i for i in desired
               if by_id.get(normalize(i)) or by_id.get(normalize(desired[i]["name"]))}
    specs = []
    for i, d in desired.items():
        if i not in split_ids:
            specs.append((i, d))
            continue
        for plan in ("go", "zen"):
            sd = dict(d)
            sd["plan"] = plan
            sd["alsoOnZen"] = False   # each plan has its own row now
            sd["_split"] = True
            specs.append((i, sd))

    # Match each spec to an existing row: same plan first, then any unclaimed
    # row for that id (so a model that changed plan is updated, not duplicated).
    claimed = []
    claimed_ids = set()
    matched = {}
    def _take(idx, i, d, want_plan):
        for key in (normalize(i), normalize(d["name"])):
            for row in by_id.get(key, []):
                if id(row) in claimed_ids:
                    continue
                if want_plan is not None and row.get("plan") != want_plan:
                    continue
                claimed.append(row)
                claimed_ids.add(id(row))
                matched[idx] = row
                return True
        return False
    for idx, (i, d) in enumerate(specs):
        _take(idx, i, d, d["plan"])
    for idx, (i, d) in enumerate(specs):
        if idx not in matched:
            _take(idx, i, d, None)

    # Update existing + add new
    for idx, (i, d) in enumerate(specs):
        nid = normalize(i)
        disp_norm = normalize(d["name"])
        existing = matched.get(idx)
        # Determine price: go table preferred for go models, else zen table
        price = None
        if d["plan"] == "go":
            price = go_pricing.get(nid) or go_pricing.get(disp_norm) or zen_pricing.get(nid) or zen_pricing.get(disp_norm)
        else:
            price = zen_pricing.get(nid) or zen_pricing.get(disp_norm)
        if not price:
            price = None

        if existing is None:
            row = {
                "name": d["name"],
                "rank": None,
                "codingIndex": None,
                "inputCost": price[0] if price else d["inputCost"],
                "outputCost": price[1] if price else d["outputCost"],
                "cachedReadCost": price[2] if price else d["cachedReadCost"],
                "context": d["context"],
                "params": d.get("params"),
                "plan": d["plan"],
            }
            if d.get("alsoOnZen"):
                row["alsoOnZen"] = True
            if i in KNOWN_URLS:
                row["hfUrl"] = KNOWN_URLS[i]
            # Go usage limit (dollars) — only for Go plan models
            if d["plan"] == "go":
                go_u = go_usage.get(nid) or go_usage.get(disp_norm)
                if go_u is not None:
                    row["goUsage"] = go_u
            # null price -> treat as Free
            if row["inputCost"] is None: row["inputCost"] = 0
            if row["outputCost"] is None: row["outputCost"] = 0
            if row["cachedReadCost"] is None: row["cachedReadCost"] = 0
            # A split sibling is the same model under a second plan, not a new
            # arrival, so it gets no addedOn (and no green "(New)" badge).
            if not (d.get("_split") and i in had_row):
                _insert_after(row, "addedOn", today.isoformat(), "hfUrl")
            added.append((d["name"], f"{i} [{d['plan']}]" if d.get("_split") else i))
            if not dry_run:
                models.append(row)
        else:
            updates = {}
            # canonical display name (e.g. DeepSeek / MiniMax casing from DISPLAY_NAME)
            if i in DISPLAY_NAME and existing.get("name") != d["name"]:
                updates["name"] = d["name"]
            # plan
            if existing.get("plan") != d["plan"]:
                updates["plan"] = d["plan"]
            # alsoOnZen (Go-plan model also available on Zen pay-as-you-go)
            want_zen = bool(d.get("alsoOnZen"))
            has_zen = bool(existing.get("alsoOnZen"))
            if want_zen != has_zen:
                updates["alsoOnZen"] = want_zen
            # hfUrl (maintain for existing rows when a known URL exists; never auto-clear)
            if i in KNOWN_URLS and existing.get("hfUrl") != KNOWN_URLS[i]:
                updates["hfUrl"] = KNOWN_URLS[i]
            # context (only update if we have a real value)
            if d["context"] and existing.get("context") != d["context"]:
                updates["context"] = d["context"]
            # params (only update if we have a verified value)
            if d.get("params") is not None and existing.get("params") != d["params"]:
                updates["params"] = d["params"]
            # also clear stale params if override removed (set to None -> show —)
            elif d.get("params") is None and "params" in existing and existing.get("params") is not None:
                # keep existing value if no override; don't auto-clear
                pass
            # pricing
            if price:
                for field, pos in (("inputCost", 0), ("outputCost", 1), ("cachedReadCost", 2)):
                    newv = price[pos]
                    if newv is None:
                        continue
                    old = existing.get(field)
                    if old is None or abs(old - newv) > 1e-9:
                        updates[field] = newv
            # Go usage limit (dollars included)
            if d["plan"] == "go":
                new_go = go_usage.get(nid) or go_usage.get(disp_norm)
                old_go = existing.get("goUsage")
                # normalize None vs missing
                if new_go is not None and (old_go is None or abs(old_go - new_go) > 1e-9):
                    updates["goUsage"] = new_go
                elif new_go is None and old_go is not None:
                    updates["goUsage"] = None
            else:
                if "goUsage" in existing:
                    updates["goUsage"] = None
            if updates:
                changed.append((existing.get("name"), updates))
                if not dry_run:
                    for k, v in updates.items():
                        if k == "alsoOnZen" and v is False:
                            existing.pop("alsoOnZen", None)
                        elif k == "goUsage" and v is None:
                            existing.pop("goUsage", None)
                        else:
                            existing[k] = v

    # Normalize display names on retired Zen/Go rows not visited in desired
    visited_rows = {id(r) for r in claimed}
    for m in models:
        if m.get("plan") == "openrouter" or id(m) in visited_rows:
            continue
        canon_disp = DISPLAY_NAME.get(catalog_id_for(m["name"]))
        if canon_disp and m["name"] != canon_disp:
            changed.append((m["name"], {"name": canon_disp}))
            if not dry_run:
                m["name"] = canon_disp

    if not dry_run:
        data["models"].sort(key=lambda x: x["name"].lower())
    return added, changed

def bench_slug_for(name: str) -> str:
    """Best-effort BenchLM slug for an OpenCode model name."""
    if name in BENCH_SLUG_OVERRIDES:
        return BENCH_SLUG_OVERRIDES[name]
    return id_from_name(name)

# BenchLM coding benchmark fields merged into each model (null if unpublished).
BENCH_FIELDS = ("codingIndex", "swePro", "bugHunt", "frontierCode2", "terminalBench2", "terminalBench4", "deepSwe")

def bench_item_for(model_name, field, by_slug, by_norm):
    """Resolve the BenchLM item for a model+field (per-field slug overrides)."""
    if field in ("swePro", "bugHunt", "frontierCode2", "terminalBench", "terminalBench2", "terminalBench4", "deepSwe"):
        slug = BENCH_SLUG_OVERRIDES_RELEASED.get(model_name) or bench_slug_for(model_name)
    else:
        slug = bench_slug_for(model_name)
    # BenchLM spells version slugs both ways ("claude-fable-5-2" vs "claude-fable-5.2"
    # as derived from the display name), so try the dotted slug, its dash-normalized
    # form, and finally a normalized display-name match.
    item = by_slug.get(slug)
    if not item and "." in slug:
        item = by_slug.get(slug.replace(".", "-"))
    return item or by_norm.get(normalize(model_name))

def _bench_num(v):
    """Numeric value of a stored benchmark cell; tolerates strings like '9.67?'."""
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        try:
            return float(str(v).rstrip("?").strip())
        except ValueError:
            return None

def merge_benchmarks(models, bench_items, dry_run=False):
    """Merge coding benchmark scores (BENCH_FIELDS) from BenchLM into models."""
    by_slug = {}
    by_norm = {}
    for it in bench_items:
        by_slug[it.get("slug")] = it
        by_norm[normalize(it.get("model"))] = it

    # Migrate legacy single-column terminalBench to terminalBench2
    for m in models:
        if "terminalBench" in m:
            legacy_tb = m.pop("terminalBench")
            if "terminalBench2" not in m:
                _set_bench_field(m, "terminalBench2", legacy_tb)

    changed = []
    for m in models:
        for field in BENCH_FIELDS:
            # OpenRouter rows carry build-matched OPENROUTER_CODING_INDEX snapshots
            # (with missing values filled by cross_copy_benchmarks).
            if field == "codingIndex" and m.get("plan") == "openrouter":
                continue
            if field in BENCH_VALUE_OVERRIDES.get(m["name"], {}):
                # A curated override is authoritative: apply_bench_overrides runs after
                # this pass, so merging the source value here would only make every run
                # report the same flip-flop (e.g. DeepSeek V4 Pro terminalBench4
                # 6.7 -> 14.1) without ever persisting it.
                continue
            it = bench_item_for(m["name"], field, by_slug, by_norm) or {}
            coding = it.get("benchmarks", {}).get("coding", {}) or {}
            agentic = it.get("benchmarks", {}).get("agentic", {}) or {}
            if field == "codingIndex":
                score = coding.get("aaCodingIndex")
            elif field == "bugHunt":
                # BenchLM's import of the Bug Hunt board wins where it exists;
                # the publisher's own leaderboard (bughunt.productcompass.pm)
                # fills models BenchLM has not imported yet. Both report planted
                # bugs fixed out of 105, so the values are directly comparable.
                score = coding.get("bug-hunt-bench")
                if score is None:
                    score = BUG_HUNT_FALLBACKS.get(m["name"])
                if score is None:
                    # Free/Contributor variants are the same underlying model.
                    base = re.sub(r"\s+(Contributor\s+Free|Contributor|Free)$", "", m["name"],
                                  flags=re.IGNORECASE)
                    score = BUG_HUNT_FALLBACKS.get(base)
            elif field == "terminalBench2":
                # Official boards first (2.1 preferred over 2.0), then Artificial
                # Analysis' independent 2.1 run to fill models no board has scored.
                # Vals AI's 2.1 mirror is deliberately not used: across the 31 models
                # both cover it runs a median 11.2 points below the official board
                # (its own harness, not the vendor agent), so filling only the
                # board-less models with it would penalise them relative to peers.
                score = (coding.get("terminalBench21") if coding.get("terminalBench21") is not None
                         else agentic.get("terminalBench21") if agentic.get("terminalBench21") is not None
                         else coding.get("terminalBench2") if coding.get("terminalBench2") is not None
                         else agentic.get("terminalBench2") if agentic.get("terminalBench2") is not None
                         else agentic.get("aaTerminalBench21"))
            elif field == "terminalBench4":
                # prefer Terminal-Bench 4.1, fall back to 4.0, then AA Terminal-Bench 4.0
                score = (coding.get("terminalBench41") if coding.get("terminalBench41") is not None
                         else agentic.get("terminalBench41") if agentic.get("terminalBench41") is not None
                         else coding.get("terminalBench4") if coding.get("terminalBench4") is not None
                         else agentic.get("terminalBench4") if agentic.get("terminalBench4") is not None
                         else agentic.get("aaTerminalBench4"))
            else:
                score = coding.get(field)
            if score is None:
                continue
            old = m.get(field)
            old_num = _bench_num(old)
            if old_num is None or abs(old_num - score) > 1e-9:
                changed.append((field, m["name"], old, score))
                if not dry_run:
                    _set_bench_field(m, field, score)
    return changed

# Released-build BenchLM slug overrides. Some rows publish their measured AA Coding
# Index on a preview snapshot but report swePro/Terminal-Bench/DeepSWE for the final
# build, which BenchLM tracks under its own slug (e.g. Qwen3.8 Max Preview 71.8 AA
# index vs Qwen3.8 Max 67.7 swePro / 86.6 Terminal-Bench 2.1 / 56.6 DeepSWE).
BENCH_SLUG_OVERRIDES_RELEASED = {
    "Qwen3.8 Max": "qwen3-8-max",
}

# Bug Hunt Bench scores for models the publisher has evaluated but BenchLM has
# not imported yet: {name: planted bugs fixed (out of 105)}. These are fallbacks
# only — a BenchLM value (coding["bug-hunt-bench"]) always wins once it exists.
# Source: https://bughunt.productcompass.pm/ (best non-superseded configuration
# per model; blind-graded across 105 bugs planted in two production TypeScript
# repos, 23 of which no model has fixed). For DeepSeek V4.1 Flash the publisher
# ran the same 1017 build under several agents; its best non-superseded run
# (42.7, DeepSeek Harness, DeepSeek's own first-party agent) is not used because
# BenchLM already carries 39.1 for that build (Claude Code / DeepSeek API, max
# effort, mean of 7 runs, 2026-10-18), and a BenchLM value always wins. Both are
# the 1017 build Zen and Go serve, not different builds; the pre-1017 September
# build scored 21.7 (Claude Code, max, mean of 3). Values are a count, not a
# percentage: the ranking converts p = fixed / 105 * 100 before the logit.
BUG_HUNT_FALLBACKS = {
    "Claude Fable 5": 29,      # publisher "Fable 5" (Claude Code, max)
    "Claude Opus 4.8": 15,     # publisher "Opus 4.8" (Claude Code, max)
    "Claude Sonnet 5": 9,      # publisher "Sonnet 5" (Claude Code, high)
    "Claude Haiku 4.5": 1.5,   # publisher "Haiku 4.5" (Claude Code, default)
    "GPT-6 Sol": 29.3,         # Codex CLI, max
    "GPT 5.6 Terra": 32,       # Codex CLI, max
    "GPT 5.6 Luna": 31.3,      # Codex CLI, max
    "Gemini 3.7 Flash": 22,    # Gemini CLI, high
    "Qwen3.8 Flash": 26,       # Claude Code / Alibaba API, max
    "MiMo V2.6 Flash": 23.3,   # Claude Code / OpenRouter, default
    "Mistral Large 4": 15,     # Claude Code / OpenRouter, high
    "Hy4 Preview": 18,         # Claude Code / OpenRouter, default
    "DeepSeek V4 Pro": 16,     # Claude Code / DeepSeek API, max
    "DeepSeek V4 Flash": 14,   # Claude Code / OpenRouter, default
    "Grok 4.5": 17,            # Grok Build CLI (ACP), high
    "Muse Spark 1.2": 17,      # Claude Code / Meta API, xhigh
    "Muse Ember 1.1": 34.8,    # Muse Code / Meta API, max effort, mean of 5 (BenchLM has no scores yet)
    "GPT-6.1 Terra": 40.7,     # Codex CLI, max, mean of 3
    # The Zen row spells the model with hyphens; the publisher and the Go/OpenRouter
    # rows use spaces, so the alias has to be listed separately.
    "MiMo-V2.6-Flash": 23.3,   # Claude Code / OpenRouter, default
}

# Hardcoded SWE-bench Pro scores not tracked by BenchLM, sourced from Scale AI's
# standardized SWE-bench Pro public leaderboard (labs.scale.com/leaderboard/swe_bench_pro_public).
SWE_PRO_OVERRIDES = {
    "Claude Haiku 4.5": 39.45,  # claude-4-5-haiku, ±3.55, Scale standardized public set
    # Scale AI SWE-bench Pro public leaderboard, entries BenchLM has not imported
    # (checked 2026-12-02; the board's "public" tab).
    "Claude Sonnet 4.5": 43.6,   # claude-4-5-Sonnet, rank 7
    "Claude Sonnet 4": 42.7,     # claude-4-Sonnet, rank 9 (N.A. row, kept for the record)
    "GPT 5": 41.78,              # gpt-5-2025-08-07 (High), rank 10
    "GPT 5.2 Codex": 41.04,      # gpt-5.2-codex, rank 11
    "Gemini 3 Flash": 34.63,     # gemini-3-flash, rank 15 (N.A. row)
    "Gemini 3.1 Pro": 46.1,      # gemini-3.1-pro (thinking), rank 5 (N.A. row)
    # MiniMax's launch post (2026-02-12): SWE-bench Pro public set, Claude Code
    # scaffolding with the default system prompt overridden, mean of 4 runs.
    "MiniMax M2.5": 55.4,
    # Tencent self-reported in the official Hy3 repo (github.com/Tencent-Hunyuan/Hy3),
    # corroborated by ayautomate + codingfleet comparisons. No Scale standardized
    # entry exists for any Hy model, so this is a vendor-scaffold number — comparable
    # to Hy4 Preview's 65.7 (same vendor family), not to Scale-board scores.
    "Hy3": 57.9,
}

# Hardcoded scores for other benchmark fields BenchLM lacks or that need suppression: {name: {field: score}}.
BENCH_VALUE_OVERRIDES = {
    # Recursive self-reported on the RecursiveSI/flint model card (Terminus 2 harness,
    # avg pass@1 over >=5 attempts; web-retrieved solutions counted as failures).
    # Its "SWE-bench Pro v2" 89.7 is a different benchmark from Scale's SWE-bench Pro,
    # so swePro stays null.
    "Flint 40B Free": {"terminalBench2": 54.9},
    # Artificial Analysis' flawed Terminal-Bench 4.0 run (2/66 tasks resolved,
    # 3.0%) is not used; the official 4.1 board's Beam 1.0 entry (mini-swe-agent,
    # 6.36%) is the representative score and matches BenchLM.
    "Beam Free": {"terminalBench4": 6.4, "frontierCode2": 3.4},  # FC2: max, Devin CLI
    # Terminal-Bench 4.0 evaluations from Vals AI / Artificial Analysis
    "Qwen3.8 Flash": {"terminalBench4": 25.3},
    "Qwen3.8 Max": {"terminalBench4": 38.9},
    "DeepSeek V4 Flash": {"terminalBench4": 31.2},
    "DeepSeek V4 Flash 0731": {"terminalBench4": 31.2},
    "DeepSeek V4 Pro": {"terminalBench4": 14.1},
    "DeepSeek V4 Pro 0813": {"terminalBench4": 14.1},
    # Kimi K3's only Terminal-Bench 4 run is the official tbench.ai 4.0 board entry
    # (Moonshot AI via Claude Code, max reasoning, 22.42%); Vals' 4.0 mirror agrees
    # at 17.2%. Its Terminal-Bench 2.1 score (88.3) is a different suite.
    "Kimi K3": {"terminalBench4": 22.4},
    # Vals AI Terminal-Bench 4.0 mirror only (no official-board or AA run exists).
    # These preview/early builds score far below their later siblings on 4.0
    # (Muse Spark 1.3 14.9 official, Hy4 44.4).
    "Hy4 Preview": {"terminalBench4": 8.1},
    "Muse Spark 1.2": {"terminalBench4": 6.1},
    "Muse Spark 1.2 Contributor": {"terminalBench4": 6.1},
    # Datacurve DeepSWE evaluations
    "Claude Haiku 5.5": {"deepSwe": 59.9},
    "Claude Sonnet 5": {"deepSwe": 53.8},
    "Claude Opus 4.8": {"deepSwe": 59.0},
    "GLM-5.2": {"deepSwe": 46.2},
    "Mistral Large 4": {"deepSwe": 61.7},
    # Datacurve's own DeepSWE v1.1 board (https://deepswe.datacurve.ai, updated
    # 2026-09-22) — models BenchLM has no DeepSWE row for. Best pass@1 per model.
    "Claude Fable 5": {"deepSwe": 70},
    "Gemini 3.5 Flash": {"deepSwe": 36},
    "GPT 5.5": {"deepSwe": 67},
    # Cognition's FrontierCode 2.0 board (https://cognition.com/frontiercode),
    # which BenchLM mirrors but has not imported for these rows. Score is the
    # mergeability aggregate at the model's headline effort.
    "GLM-5.3": {"frontierCode2": 20.2},        # max, Devin CLI
    "GLM-5.3-Flash": {"frontierCode2": 14.9},  # max, Devin CLI
    # Official Terminal-Bench boards (https://www.tbench.ai; leaderboard-read API).
    # BenchLM has no 2.x score for these rows; values are the best verified run per
    # model (harness in parentheses), from the 2.0 board unless noted.
    "Claude Haiku 4.5": {"terminalBench2": 29.83},   # Mini-SWE-Agent
    "GPT 5": {"terminalBench2": 49.61},              # Codex CLI
    "GPT 5 Codex": {"terminalBench2": 44.33},        # Codex CLI
    "GPT 5 Nano": {"terminalBench2": 11.46},         # Codex CLI
    "GPT 5.1": {"terminalBench2": 47.58},            # Terminus 2
    "GPT 5.1 Codex": {"terminalBench2": 57.75},      # Crux
    "GPT 5.1 Codex Max": {"terminalBench2": 60.45},  # Codex CLI
    "GPT 5.1 Codex Mini": {"terminalBench2": 43.15}, # Crux
    "GPT 5.2": {"terminalBench2": 62.92},            # Codex CLI
    "Gemini 3 Flash": {"terminalBench2": 51.69},     # Terminus 2, 2.0 board
    "Gemini 3.1 Pro": {"terminalBench2": 65.84},     # Gemini CLI, 2.1 board
    # MiniMax launch post (2026-02-12): Terminal-Bench 2.0, Claude Code 2.0.64,
    # mean of 4 runs. The official board carries only unverified user submissions
    # for this model, so the vendor's run is the reference number.
    "MiniMax M2.5": {"terminalBench2": 51.7},
    # Artificial Analysis independent runs BenchLM did not import:
    # Grok Build 0.1 (0616 snapshot) AA Coding Index 51.5 and AA Terminal-Bench 2.1 52.1.
    "Grok Build 0.1": {"codingIndex": 51.5, "terminalBench2": 52.1},
    # Solar Mini 4's only agentic coding run: AA's Terminal-Bench 4.0 1.0%
    # (no official-board entry exists). Left in because the model is a 3B-active
    # mini whose peers (Nemotron 3.5 Super VL 0.3) sit in the same range.
    "Solar Mini 4": {"terminalBench4": 1.0},
}

# Free-tier variants publish no benchmark runs of their own; they serve the same
# model as their non-free counterpart, so they inherit its scores.
# (Z.ai confirms Ox Alpha was the internal testing name for GLM-5.3-Flash.)
BENCH_INHERIT_FROM = {
    "DeepSeek V4 Flash Free": "DeepSeek V4 Flash",
    "MiMo-V2.5 Free": "MiMo-V2.5",
    "Hy3 Free": "Hy3",
    "Hy4 flash Free": "Hy4 flash",
    "Ox Alpha Free": "GLM-5.3-Flash",
    "Laguna S 2.1 Free": "Laguna S 2.1",
    "Muse Spark 1.2 Contributor Free": "Muse Spark 1.2",
    "Muse Spark 1.3 Free": "Muse Spark 1.3",
    "GLM-5.3-Flash Free": "GLM-5.3-Flash",
    "DeepSeek V4.1 Flash 1017 Free": "DeepSeek V4.1 Flash 1017",
    "MiniMax M3.1 Flash Free": "MiniMax M3.1 Flash",
    "Step 5 Preview Free": "Step 5 Preview",
    "LongCat 2.5 Preview Free": "LongCat 2.5 Free",
    # Free Zen row of a model the Go/OpenRouter rows already carry.
    "Qwen4 Max Free": "Qwen4 Max",
    # Same weights, larger context / faster serving, no runs of its own:
    # Beam Contributor is Beam Free at 1M context; GLM-5.3-FlashX is Z.ai's
    # 200 tok/s serving variant of GLM-5.3-Flash (docs.z.ai/guides/vlm/glm-5.3-flash).
    "Beam Contributor": "Beam Free",
    "GLM 5.3 FlashX": "GLM-5.3-Flash",
    # Zen's 10x-priced faster tier of the 1017 build (same weights, same canonical
    # model in models.dev); no runs of its own.
    "DeepSeek V4.1 Flash Ultra Fast": "DeepSeek V4.1 Flash 1017",
}

def inherit_benchmarks(models, bench_items, dry_run=False):
    """Copy benchmark scores from each free variant's non-free counterpart (BENCH_INHERIT_FROM)."""
    by_slug = {}
    by_norm = {}
    for it in bench_items:
        by_slug[it.get("slug")] = it
        by_norm[normalize(it.get("model"))] = it

    rows_by_name = {}
    for r in models:
        rows_by_name.setdefault(r["name"], []).append(r)

    changed = []
    for m in models:
        counterpart = BENCH_INHERIT_FROM.get(m["name"])
        if not counterpart:
            continue
        it = by_slug.get(bench_slug_for(counterpart)) or by_norm.get(normalize(counterpart))
        if not it:
            it = {}
        coding = it.get("benchmarks", {}).get("coding", {}) or {}
        # Fields BenchLM lacks (e.g. codingIndex from the OpenRouter snapshot) are
        # filled from the counterpart's own row; existing values are never overwritten.
        for field in ("codingIndex", "swePro", "bugHunt", "frontierCode2", "terminalBench2", "terminalBench4", "deepSwe"):
            if m.get(field) is not None:
                continue
            val = next((r.get(field) for r in rows_by_name.get(counterpart, [])
                        if r is not m and r.get(field) is not None), None)
            if val is not None:
                changed.append((field, m["name"], None, val))
                if not dry_run:
                    _set_bench_field(m, field, val)
        agentic = it.get("benchmarks", {}).get("agentic", {}) or {}
        pairs = [
            ("codingIndex", coding.get("aaCodingIndex")),
            ("swePro", coding.get("swePro")),
            ("bugHunt", coding.get("bug-hunt-bench")),
            ("frontierCode2", coding.get("frontierCode2")),
            ("deepSwe", coding.get("deepSwe")),
            ("terminalBench2", (coding.get("terminalBench21") if coding.get("terminalBench21") is not None
                               else agentic.get("terminalBench21") if agentic.get("terminalBench21") is not None
                               else coding.get("terminalBench2") if coding.get("terminalBench2") is not None
                               else agentic.get("terminalBench2"))),
            ("terminalBench4", (coding.get("terminalBench41") if coding.get("terminalBench41") is not None
                               else agentic.get("terminalBench41") if agentic.get("terminalBench41") is not None
                               else coding.get("terminalBench4") if coding.get("terminalBench4") is not None
                               else agentic.get("terminalBench4") if agentic.get("terminalBench4") is not None
                               else agentic.get("aaTerminalBench4"))),
        ]
        for field, score in pairs:
            if score is None:
                continue
            if field in BENCH_VALUE_OVERRIDES.get(m["name"], {}) or (field == "swePro" and m["name"] in SWE_PRO_OVERRIDES):
                continue
            old = m.get(field)
            old_num = _bench_num(old)
            if old_num is None or abs(old_num - score) > 1e-9:
                changed.append((field, m["name"], old, score))
                if not dry_run:
                    _set_bench_field(m, field, score)
    return changed

def apply_bench_overrides(models, dry_run=False):
    """Apply hardcoded benchmark overrides (e.g. Scale SWE-bench Pro scores BenchLM lacks)."""
    changed = []
    for m in models:
        score = SWE_PRO_OVERRIDES.get(m["name"])
        if score is None:
            continue
        old = m.get("swePro")
        old_num = _bench_num(old)
        if old_num is None or abs(old_num - score) > 1e-9:
            changed.append(("swePro", m["name"], old, score))
            if not dry_run:
                _set_bench_field(m, "swePro", score)
    for m in models:
        for field, score in BENCH_VALUE_OVERRIDES.get(m["name"], {}).items():
            old = m.get(field)
            if score is None:
                if old is not None:
                    changed.append((field, m["name"], old, None))
                    if not dry_run:
                        m[field] = None
                continue
            old_num = _bench_num(old)
            if old_num is None or abs(old_num - score) > 1e-9:
                changed.append((field, m["name"], m.get(field), score))
                if not dry_run:
                    _set_bench_field(m, field, score)
    return changed

# Uncertain benchmark values, stored verbatim (with a trailing "?") on rows whose
# identity is unconfirmed. Big Pickle's scores are its presumed GLM-4.6 identity's;
# a real published score for the model itself replaces these automatically (the
# merge functions compare numerically, so "9.67?" == 9.67 and real data wins).
UNCERTAIN_BENCH_OVERRIDES = {
    "Big Pickle": {
        # GLM-4.6 on Scale AI's SWE-bench Pro public leaderboard: 9.67 ±2.15,
        # rank ~21 (leaderboard max 66.5), entry created 2026-01-27.
        "swePro": "9.67?",
        # Terminal-Bench v2.1 49.4% — Artificial Analysis's own independent run,
        # embedded in https://artificialanalysis.ai/models/glm-4-6-reasoning
        # (terminalbenchV21 = 0.4944; AA displays it rounded as 49%).
        "terminalBench2": "49.4?",
    },
}

# canonical key placement for benchmark fields: each goes after its predecessor
_BENCH_FIELD_PREDS = {
    "codingIndex": ("context",),
    "swePro": ("codingIndex", "context"),
    "bugHunt": ("swePro", "codingIndex", "context"),
    "frontierCode2": ("bugHunt", "swePro", "codingIndex", "context"),
    "terminalBench2": ("frontierCode2", "bugHunt", "swePro", "codingIndex", "context"),
    "terminalBench4": ("terminalBench2", "frontierCode2", "bugHunt", "swePro", "codingIndex", "context"),
    "deepSwe": ("terminalBench4", "terminalBench2", "frontierCode2", "bugHunt", "swePro", "codingIndex", "context"),
}

def _set_bench_field(m, field, val):
    """Set a benchmark field on a row, keeping canonical key order."""
    if field in m:
        m[field] = val
        return
    for after in _BENCH_FIELD_PREDS.get(field, ()):
        if after in m:
            _insert_after(m, field, val, after)
            return
    m[field] = val

def apply_uncertain_bench_overrides(models, dry_run=False):
    """Set uncertain (identity-inferred) benchmark values verbatim, with '?' intact."""
    changed = []
    for m in models:
        for field, val in UNCERTAIN_BENCH_OVERRIDES.get(m["name"], {}).items():
            if str(m.get(field)) == str(val):
                continue
            changed.append((field, m["name"], m.get(field), val))
            if dry_run:
                continue
            _set_bench_field(m, field, val)
    return changed

def cross_copy_benchmarks(models, dry_run=False):
    """Fill missing benchmark scores by copying between rows for the same model.

    Zen/Go rows and their OpenRouter twins share the same underlying model, so
    any benchmark field published for one and missing on the other (including
    codingIndex, which merge_benchmarks never touches) is copied across.
    Existing values are never overwritten.
    """
    groups = {}
    for m in models:
        groups.setdefault(normalize(m["name"]), []).append(m)
    changed = []
    for rows in groups.values():
        if len(rows) < 2:
            continue
        for field in ("codingIndex", "swePro", "bugHunt", "frontierCode2", "terminalBench2", "terminalBench4", "deepSwe"):
            have = [m for m in rows if m.get(field) is not None]
            if not have or len(have) == len(rows):
                continue
            val = have[0].get(field)
            for m in rows:
                if m.get(field) is None:
                    changed.append((field, m["name"], None, val))
                    if not dry_run:
                        _set_bench_field(m, field, val)
    return changed

# Availability: models.dev is the catalog OpenCode's model picker consumes.
# A model is (N.A.) when it has no non-deprecated entry in either the `opencode`
# (Zen pay-as-you-go) or `opencode-go` (Go plan) provider.
UNAVAILABLE_STATUSES = {"deprecated"}
STATUS_ALIAS_IDS = {"x-preview-f-free": ("x-preview-f-free", "ox-alpha-free")}

def is_available(mid, md, mdgo):
    """True if the model is selectable in OpenCode (active entry in either provider)."""
    aliases = {normalize(a) for a in STATUS_ALIAS_IDS.get(mid, (mid,))} | {normalize(mid)}
    for prov in (md, mdgo):
        for pid, entry in prov.items():
            if normalize(pid) not in aliases:
                continue
            st = entry.get("status")
            if st is None or st not in UNAVAILABLE_STATUSES:
                return True
    return False

def _insert_after(d, new_key, value, after_key):
    """Insert new_key/value into dict d right after after_key (in place)."""
    if new_key in d:
        d[new_key] = value
        return
    out = {}
    placed = False
    for k, v in d.items():
        out[k] = v
        if k == after_key:
            out[new_key] = value
            placed = True
    if not placed:
        out[new_key] = value
    d.clear()
    d.update(out)

def _add_month(d):
    """Same calendar day next month, clamped to month end."""
    m = d.month + 1
    y = d.year + (m - 1) // 12
    m = (m - 1) % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))

def _new_expired(today, iso):
    """True if an `addedOn` date is one month old or older (New badge lapses)."""
    try:
        added = date.fromisoformat(iso)
    except (TypeError, ValueError):
        return True
    return today >= _add_month(added)

def prune_new_flags(models, today, dry_run=False):
    """Drop `addedOn` from rows whose New badge has lapsed (one month). Returns names."""
    expired = []
    for m in models:
        if "addedOn" not in m:
            continue
        if not _new_expired(today, m["addedOn"]):
            continue
        expired.append(m["name"])
        if not dry_run:
            m.pop("addedOn", None)
    return expired

def apply_na_flags(models, md, mdgo, catalog_ids=(), zen_ids=(), go_ids=(),
                   split_ids=(), dry_run=False, today=None):
    """Set/unset the `na` field (Not Available) on every row.

    A model is Not Available when it has no non-deprecated entry in models.dev
    (opencode / opencode-go providers) OR it is no longer in the live Zen+Go
    catalogs. Rows are never removed; retired models simply stay flagged.
    Also maintains `naSince` (date the model was first flagged) so
    prune_na_models.py can retire rows that have been N.A. for over 6 months.
    Returns list of (name, kind) where kind is 'flag' | 'unflag' | 'backfill'.

    Ids in `split_ids` carry one row per plan, so each row is checked against
    only its own plan's catalog and provider: a model that leaves Zen but stays
    on the Go plan flags its Zen row and keeps its Go row available.
    """
    if today is None:
        today = date.today()
    cat_norm = {normalize(i) for i in catalog_ids}
    zen_norm = {normalize(i) for i in zen_ids}
    go_norm = {normalize(i) for i in go_ids}
    split_norm = {normalize(i) for i in split_ids}
    changed = []
    for m in models:
        if m.get("plan") == "openrouter":
            continue  # availability maintained via the OpenRouter catalog sync
        mid = catalog_id_for(m["name"])
        plan = m.get("plan")
        if normalize(mid) in split_norm and plan in ("zen", "go"):
            listed = zen_norm if plan == "zen" else go_norm
            provider = (md, {}) if plan == "zen" else ({}, mdgo)
            na = normalize(mid) not in listed or not is_available(mid, *provider)
        else:
            na = normalize(mid) not in cat_norm or not is_available(mid, md, mdgo)
        if bool(m.get("na")) == na and (not na or m.get("naSince")):
            continue
        kind = "flag" if na else "unflag"
        if na and bool(m.get("na")) and not m.get("naSince"):
            kind = "backfill"
        changed.append((m["name"], kind))
        if dry_run:
            continue
        if na:
            if "na" not in m:
                _insert_after(m, "na", True, "plan")
            else:
                m["na"] = True
            _insert_after(m, "naSince", today.isoformat(), "na")
        else:
            m.pop("na", None)
            m.pop("naSince", None)
    return changed

# Benchmark weights for ranking: higher weight for modern/rigorous suites,
# lower weight for older/saturated suites (which serve primarily as anchors).
# The AA Coding Index is deliberately NOT here: it is itself a composite of other
# benchmarks (Artificial Analysis' current Coding Agent Index averages
# FrontierCode-AA 2.0, Terminal-Bench 4.1 and SWE-Atlas-QnA-AA; the older one used
# Terminal-Bench Hard + SciCode), so ranking on it would count Terminal-Bench and
# FrontierCode twice. It stays a display column, filter and per-benchmark rank.
BENCH_WEIGHTS = {
    "terminalBench4": 1.5,  # Modern uncontaminated agentic terminal benchmark
    "deepSwe":        1.5,  # Contamination-free long-horizon repo benchmark
    "swePro":         1.0,  # Standard reference coding benchmark
    "bugHunt":        1.0,  # 2026 blind-graded real-bug repair (single publisher, TS-only)
    "frontierCode2":  0.5,  # Mergeability (maintainer-merge rubric); sparse + harness varies by row
    "terminalBench2": 0.5,  # Legacy early-2026 suite, largely saturated
}

BENCH_FIELDS = ("codingIndex", "swePro", "bugHunt", "frontierCode2", "terminalBench2", "terminalBench4", "deepSwe")
# Suites that feed the composite rank: every displayed benchmark except the AA
# Coding Index (a composite of benchmarks, see above).
RANK_FIELDS = tuple(f for f in BENCH_FIELDS if f != "codingIndex")


def _parse_bench_score(v):
    """(value, uncertain) for a benchmark cell; a trailing '?' marks an inferred score."""
    if v is None:
        return None, False
    if isinstance(v, (int, float)):
        return float(v), False
    if isinstance(v, str):
        uncertain = "?" in v
        s = v.rstrip("?").strip()
        try:
            return float(s), uncertain
        except ValueError:
            return None, False
    return None, False


def _canonical_bench_id(name):
    """Canonical model identity shared by a model's Free/Contributor/OpenRouter/dated
    twins and its BENCH_INHERIT_FROM aliases, so they rank as one model."""
    cur = name
    visited = set()
    while cur in BENCH_INHERIT_FROM and cur not in visited:
        visited.add(cur)
        cur = BENCH_INHERIT_FROM[cur]
    cur = re.sub(r"\s+(Contributor\s+Free|Contributor|Free)$", "", cur, flags=re.IGNORECASE)
    # OpenRouter exposes dated builds of a model that is already listed under its
    # bare name ("DeepSeek V4 Pro 0813" vs "DeepSeek V4 Pro"). They are the same
    # underlying model, so they share a canonical identity: otherwise the dated
    # build double-counts its scores during calibration and consumes a rank slot.
    # A dated build whose scores really differ still gets its own rating via the
    # `diverges` branch in compute_model_ranks, so merging the identity is safe.
    cur = re.sub(r"\s+\d{4}$", "", cur)
    return normalize(cur)


def _canonical_profiles(models):
    """Per canonical model: {field: value} and {field: uncertain}. Zen/Go and active
    rows take precedence over 1-decimal OpenRouter snapshots, and a confirmed value
    always wins over an uncertain ('?') one for the same canonical field."""
    canon_scores, canon_uncertain = {}, {}
    ordered = sorted(models, key=lambda r: (r.get("plan") == "openrouter", bool(r.get("na")), r["name"]))
    for m in ordered:
        cid = _canonical_bench_id(m["name"])
        for f in BENCH_FIELDS:
            val, uncertain = _parse_bench_score(m.get(f))
            if val is None:
                continue
            prof = canon_scores.setdefault(cid, {})
            unc = canon_uncertain.setdefault(cid, {})
            if f not in prof or (unc.get(f) and not uncertain):
                prof[f] = val
                unc[f] = uncertain
    return canon_scores, canon_uncertain


def compute_bench_ranks(models, dry_run=False):
    """Per-benchmark ranks, stored per row as `benchRanks` ({field: rank}).

    Each suite is ranked on its own, higher score = better, with standard competition
    ranking (ties share a rank, the next rank skips). Like the composite rank, the
    cohort is canonical models, so a model's Free/Contributor/OpenRouter/dated twins
    count once and share a rank. A row's rank is 1 + the number of canonical models
    with a strictly higher confirmed score; a row whose value differs from its
    canonical value by more than 0.1 (a build-divergent OpenRouter row) is placed by
    its own value, while rounded twins (74.76 vs 74.8) take the canonical value.
    Identity-inferred ('?') scores do not count against anyone; a row's own '?' score
    is placed the same way and its rank carries the trailing '?'. Rows with no
    benchmark scores carry no `benchRanks` key.
    """
    canon_scores, canon_uncertain = _canonical_profiles(models)
    confirmed = {f: sorted((sc[f] for cid, sc in canon_scores.items()
                            if f in sc and not canon_uncertain[cid][f]), reverse=True)
                 for f in BENCH_FIELDS}

    def place(f, v):
        return 1 + sum(1 for x in confirmed[f] if x > v + 1e-9)

    changed = []
    for m in models:
        cid = _canonical_bench_id(m["name"])
        base = canon_scores.get(cid, {})
        ranks = {}
        for f in BENCH_FIELDS:
            val, uncertain = _parse_bench_score(m.get(f))
            if val is None:
                continue
            if f in base and abs(val - base[f]) <= 0.1:
                val = base[f]
            r = place(f, val)
            ranks[f] = f"{r}?" if uncertain else r
        old = m.get("benchRanks")
        new = ranks or None
        if old != new:
            changed.append((m["name"], old, new))
            if not dry_run:
                if new is None:
                    m.pop("benchRanks", None)
                elif "benchRanks" in m:
                    m["benchRanks"] = new
                else:
                    _insert_after(m, "benchRanks", new, "rank")
    return changed


def compute_model_ranks(models, dry_run=False):
    """Compute global ranking across all benchmarks via log-odds latent skill with
    2-parameter Mean-Sigma anchored equating and conservative Bayesian skill (LCB).

    1. Canonical Deduplication: Variants serving the same underlying model (Free,
       Contributor, OpenRouter twins, dated OpenRouter builds such as "... 0813", and
       BENCH_INHERIT_FROM aliases) are grouped into canonical model identities so
       duplicate rows neither skew suite statistics nor create competition-rank gaps.
       Unconfirmed ('?') scores are excluded when fitting suite parameters so they
       cannot distort calibration, then evaluated afterward on the calibrated scale;
       a confirmed value always wins over an uncertain one for the same canonical
       field, and a rank resting only on uncertain scores is itself marked '?'.
    2. Log-Odds Transformation: Raw percentage scores p in (0, 100) are mapped to
       log-odds l = ln(p / (100 - p)) (Item Response Theory logistic link, clamped
       to [0.5, 99.5]%), eliminating ceiling compression on saturated suites
       (e.g. Terminal-Bench 2) and floor skew. Bug Hunt stores
       planted bugs fixed out of 105 (a count, not a percentage) and is converted
       to p = fixed / 105 * 100 first.
    3. 2-Parameter Mean-Sigma Anchored Equating: Cutting-edge suites (Terminal-Bench 4,
       DeepSWE) evaluate narrower, higher-ability frontier cohorts than broad suites.
       Reliability-weighted Mean-Sigma equating across multi-suite bridge models
       iteratively estimates both suite difficulty/location b_f and discrimination/scale
       a_f so Z_cal = (l - b_f) / a_f aligns every suite to a global N(0, 1) skill scale.
       A suite needs 3 bridge models before its scale is re-fit (2 points determine a
       Mean-Sigma fit exactly and swing wildly), a_f is bounded to [0.4, 4.0], and a
       suite with fewer than 2 confirmed values takes its moments from every score on
       that suite rather than from a raw, unequated log-odds scale.
    4. Suite Weights & Conservative Bayesian Skill (Lower Confidence Bound):
       Suites are weighted by rigor and recency (Terminal-Bench 4: 1.5x, DeepSWE: 1.5x,
       SWE-bench Pro: 1.0x, Bug Hunt: 1.0x, FrontierCode 2.0: 0.5x,
       Terminal-Bench 2: 0.5x). FrontierCode 2.0 is down-weighted because it covers a sparse
       cohort (28 rows) and its per-model runs use different agent harnesses.
       Each model's rating uses TrueSkill-style conservative posterior skill
       R = mu_post - kappa * sigma_post
       (lambda = 0.35, kappa = 0.75), where mu_post = sum(w_f * Z_cal) / (sum(w_f) + lambda)
       and sigma_post = 1 / sqrt(sum(w_f) + lambda). Unlike symmetric shrinkage toward 0,
       conservative LCB penalizes sparse single-suite coverage across the entire table
       without pulling weak single-suite models upward toward the mean. The penalty is a
       function of total suite weight (coverage), not of a model's dispersion across suites.
    5. Competition Ranking: Canonical models receive standard competition ranks (1..K);
       rows whose benchmarks materially diverge from their canonical twin (e.g. distinct
       OpenRouter builds) are scored from their own benchmarks against the canonical scale
       and clamped to 1..K; models with no benchmark scores receive None.
    """
    bench_fields = RANK_FIELDS
    LAMBDA_PRIOR = 0.35
    KAPPA_LCB = 0.75
    # Bug Hunt reports planted bugs fixed out of 105; every other suite is a %.
    BUG_HUNT_TOTAL = 105.0

    parse_score = _parse_bench_score
    canonical_id = _canonical_bench_id

    def logit(p):
        clamped = max(0.5, min(99.5, float(p))) / 100.0
        return math.log(clamped / (1.0 - clamped))

    def pct(field, value):
        """Put a suite's raw cell on the shared 0-100 percentage scale."""
        if field == "bugHunt":
            return float(value) / BUG_HUNT_TOTAL * 100.0
        return value

    # Build canonical benchmark profiles (Zen/Go and active rows take precedence over
    # 1-decimal OpenRouter snapshots; '?' uncertain values excluded from calibration).
    # A confirmed value always wins over an uncertain one for the same canonical field,
    # whichever row carries it, so a rating and its calibration never disagree about
    # which cell they are reading.
    cal_scores = {}
    canon_scores = {}
    canon_uncertain = {}
    ordered_rows = sorted(
        models,
        key=lambda r: (r.get("plan") == "openrouter", bool(r.get("na")), r["name"]),
    )
    for m in ordered_rows:
        cid = canonical_id(m["name"])
        for f in bench_fields:
            val, uncertain = parse_score(m.get(f))
            if val is None:
                continue
            prof = canon_scores.setdefault(cid, {})
            unc = canon_uncertain.setdefault(cid, {})
            if f not in prof or (unc.get(f) and not uncertain):
                prof[f] = val
                unc[f] = uncertain
            if not uncertain:
                cal_scores.setdefault(cid, {}).setdefault(f, val)

    l_cal = {cid: {f: logit(pct(f, v)) for f, v in sc.items()} for cid, sc in cal_scores.items() if sc}
    # Every score on the table, uncertain ones included: the fallback pool used to place
    # a suite that has too few confirmed values to anchor its own location and scale.
    l_all = {cid: {f: logit(pct(f, v)) for f, v in sc.items()} for cid, sc in canon_scores.items() if sc}
    if not l_all:
        return []
    if not l_cal:
        l_cal = l_all

    # Initialize suite location (b_f) and scale (a_f) in log-odds space.
    # Observed a_f across the live suites runs 0.56-1.90, so A_FLOOR/A_CAP sit well
    # outside that band: they only catch degenerate fits (a suite whose handful of
    # values happen to coincide, which would otherwise divide by ~0 and amplify every
    # later score on that suite by 10x or more).
    A_FLOOR, A_CAP = 0.4, 4.0
    MIN_MOMENT_N = 2    # values needed before a suite's own spread is trusted
    MIN_BRIDGE_N = 3    # bridge models needed to re-fit location AND scale
    a_scale = {}
    b_loc = {}
    for f in bench_fields:
        xs = [l_cal[c][f] for c in l_cal if f in l_cal[c]]
        if len(xs) < MIN_MOMENT_N:
            # Too few confirmed values to estimate a spread: widen the pool to every
            # score on the suite (uncertain ones included) rather than fall back to a
            # raw log-odds scale, which has no relation to the latent N(0, 1) scale.
            xs = [l_all[c][f] for c in l_all if f in l_all[c]]
        if not xs:
            a_scale[f], b_loc[f] = 1.0, 0.0
            continue
        mu = sum(xs) / len(xs)
        var = sum((x - mu) ** 2 for x in xs) / len(xs)
        b_loc[f] = mu
        a_scale[f] = min(max(var ** 0.5, A_FLOOR), A_CAP)

    # Iterative reliability-weighted Mean-Sigma Anchored Equating across bridge models
    for _ in range(40):
        theta = {}
        for cid, ls in l_cal.items():
            w_sum = sum(BENCH_WEIGHTS.get(f, 1.0) for f in ls)
            theta[cid] = sum(BENCH_WEIGHTS.get(f, 1.0) * ((ls[f] - b_loc[f]) / a_scale[f]) for f in ls) / w_sum
        t_vals = list(theta.values())
        t_mu = sum(t_vals) / len(t_vals)
        t_var = sum((x - t_mu) ** 2 for x in t_vals) / len(t_vals)
        t_sd = (t_var ** 0.5) if t_var > 1e-9 else 1.0

        new_a, new_b = {}, {}
        for f in bench_fields:
            bridge = []
            for cid, ls in l_cal.items():
                if f not in ls:
                    continue
                others = [g for g in ls if g != f]
                if not others:
                    continue
                w_other = sum(BENCH_WEIGHTS.get(g, 1.0) for g in others)
                t_other = sum(BENCH_WEIGHTS.get(g, 1.0) * ((ls[g] - b_loc[g]) / a_scale[g]) for g in others) / w_other
                t_other = (t_other - t_mu) / t_sd
                rel = w_other / (w_other + 1.0)
                bridge.append((rel, t_other, ls[f]))
            # Mean-Sigma over two bridge models is exactly determined and swings wildly
            # with either one, so a thin suite keeps its own moments until a third
            # bridge model makes the fit identifiable.
            if len(bridge) < MIN_BRIDGE_N:
                new_a[f], new_b[f] = a_scale[f], b_loc[f]
                continue
            w_tot = sum(w for w, _, _ in bridge)
            mx = sum(w * tx for w, tx, _ in bridge) / w_tot
            my = sum(w * ly for w, _, ly in bridge) / w_tot
            sx = (sum(w * (tx - mx) ** 2 for w, tx, _ in bridge) / w_tot) ** 0.5
            sy = (sum(w * (ly - my) ** 2 for w, _, ly in bridge) / w_tot) ** 0.5
            new_a[f] = min(max(sy / max(sx, 0.25), A_FLOOR), A_CAP)
            new_b[f] = my - new_a[f] * mx
        a_scale, b_loc = new_a, new_b

    def conservative_rating(sc):
        w_sum = sum(BENCH_WEIGHTS.get(f, 1.0) for f in sc)
        z_sum = sum(BENCH_WEIGHTS.get(f, 1.0) * ((logit(pct(f, sc[f])) - b_loc[f]) / a_scale[f]) for f in sc)
        denom = w_sum + LAMBDA_PRIOR
        return (z_sum / denom) - (KAPPA_LCB / math.sqrt(denom))

    canon_ratings = {cid: conservative_rating(sc) for cid, sc in canon_scores.items() if sc}
    sorted_cids = sorted(canon_ratings.keys(), key=lambda c: canon_ratings[c], reverse=True)
    canon_ranks = {}
    curr_rank = 1
    prev_score = None
    for idx, cid in enumerate(sorted_cids):
        score = canon_ratings[cid]
        if prev_score is not None and abs(score - prev_score) < 1e-5:
            canon_ranks[cid] = curr_rank
        else:
            curr_rank = idx + 1
            canon_ranks[cid] = curr_rank
            prev_score = score

    # Assign ranks to every row (ensuring unranked rows also carry explicit "rank": None)
    n_canon = len(sorted_cids)
    changed = []
    for m in models:
        row_sc = {}
        row_unc = {}
        for f in bench_fields:
            val, uncertain = parse_score(m.get(f))
            if val is not None:
                row_sc[f] = val
                row_unc[f] = uncertain
        if not row_sc:
            new_rank = None
        else:
            cid = canonical_id(m["name"])
            base_sc = canon_scores.get(cid, {})
            # Score build-divergent rows (e.g. distinct OpenRouter builds differing by > 0.1)
            # from their own benchmark profile; rounded twins share their canonical rank.
            diverges = any(f in base_sc and abs(row_sc[f] - base_sc[f]) > 0.1 for f in row_sc)
            if diverges:
                r_row = conservative_rating(row_sc)
                # Clamped to the canonical cohort: a divergent row rated below every
                # canonical model would otherwise be handed rank K + 1.
                new_rank = min(1 + sum(1 for c in sorted_cids if canon_ratings[c] > r_row + 1e-5),
                               n_canon)
                rated, rated_unc = row_sc, row_unc
            else:
                new_rank = canon_ranks.get(cid)
                # The rating came from the canonical profile, so that profile - not this
                # row's subset of it - decides whether the rank rests on inferred scores.
                rated = base_sc or row_sc
                rated_unc = canon_uncertain.get(cid) or row_unc
            # A rank resting only on identity-inferred ('?') scores is itself inferred:
            # it carries the same trailing '?' the score cells use, which the page
            # renders verbatim and sorts numerically.
            if new_rank is not None and rated and all(rated_unc.get(f) for f in rated):
                new_rank = f"{new_rank}?"

        has_rank_key = "rank" in m
        old_rank = m.get("rank")
        if old_rank != new_rank or not has_rank_key:
            if old_rank != new_rank:
                changed.append((m["name"], old_rank, new_rank))
            else:
                # Key absent but value already correct: still a file change, so it has
                # to be reported or main() may skip the write and lose the insertion.
                changed.append((m["name"], "(absent)", new_rank))
            if not dry_run:
                if has_rank_key:
                    m["rank"] = new_rank
                else:
                    _insert_after(m, "rank", new_rank, "name")
    return changed

def update_checked_date(index_path: Path, today) -> bool:
    """Refresh the 'Checked <date>.' footer note in the web page. Returns True if changed."""
    try:
        text = index_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    new_date = today.strftime("%b %d, %Y").replace(" 0", " ")
    new_text, n = re.subn(r'Checked [A-Z][a-z]{2} \d{1,2}, \d{4}\.', f'Checked {new_date}.', text)
    if n and new_text != text:
        index_path.write_text(new_text, encoding="utf-8")
        return True
    return False

def main():
    parser = argparse.ArgumentParser(description="Update models.json from OpenCode Zen catalog + pricing")
    parser.add_argument("--zen-url", default=DEFAULT_ZEN_URL)
    parser.add_argument("--go-url", default=DEFAULT_GO_URL)
    parser.add_argument("--go-console-url", default=DEFAULT_GO_CONSOLE_URL)
    parser.add_argument("--zen-api-url", default=DEFAULT_ZEN_API_URL)
    parser.add_argument("--go-api-url", default=DEFAULT_GO_API_URL)
    parser.add_argument("--modelsdev-url", default=DEFAULT_MODELSDEV_URL)
    parser.add_argument("--benchlm-url", default=DEFAULT_BENCHLM_URL)
    parser.add_argument("--openrouter-url", default=DEFAULT_OPENROUTER_URL)
    parser.add_argument("--openrouter-category-url", default=DEFAULT_OPENROUTER_CATEGORY_URL)
    parser.add_argument("--output", type=Path, default=DEFAULT_MODELS_PATH)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--no-sync", action="store_true", help="Only update prices of existing models")
    parser.add_argument("--ranks-only", action="store_true",
                        help="Recompute the combined and per-benchmark ranks from the existing file; no network")
    args = parser.parse_args()

    if args.ranks_only:
        data = json.loads(args.output.read_text(encoding="utf-8"))
        rank_changed = compute_model_ranks(data["models"], dry_run=args.dry_run)
        bench_rank_changed = compute_bench_ranks(data["models"], dry_run=args.dry_run)
        tag = " (dry-run)" if args.dry_run else ""
        print(f"{len(rank_changed)} rank update(s), {len(bench_rank_changed)} per-benchmark rank update(s){tag}",
              file=sys.stderr)
        if (rank_changed or bench_rank_changed) and not args.dry_run:
            args.output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"Wrote {args.output}", file=sys.stderr)
        return

    try:
        zen_ids = [d["id"] for d in fetch_json(args.zen_api_url)["data"]]
        go_ids = [d["id"] for d in fetch_json(args.go_api_url)["data"]]
    except Exception as e:
        print(f"Error fetching model catalogs: {e}", file=sys.stderr); sys.exit(1)

    zen_html = fetch_html(args.zen_url)
    go_html = fetch_html(args.go_url)
    zen_pricing = extract_pricing_table(zen_html, is_go=False)
    go_pricing = extract_pricing_table(go_html, is_go=True)
    go_usage = extract_go_usage(go_html)
    if not go_usage:
        try:
            go_usage = extract_go_console_usage(fetch_html(args.go_console_url))
        except Exception as e:
            print(f"Warning: could not fetch Go console limits: {e}", file=sys.stderr)
    try:
        mdev = fetch_json(args.modelsdev_url)
        md = mdev.get("opencode", {}).get("models", {})
        mdgo = mdev.get("opencode-go", {}).get("models", {})
    except Exception:
        md = {}
        mdgo = {}
    if not go_pricing:
        # No Go price table on the docs page any more: take each Go model's headline
        # rate from models.dev's `opencode-go` provider (base rates only).
        for gid in go_ids:
            c = _base_cost(mdgo, gid)
            if c and c[0] is not None and c[1] is not None:
                go_pricing[normalize(gid)] = c
    try:
        bench_items = fetch_json(args.benchlm_url)["items"]
    except Exception as e:
        bench_items = []
        print(f"Warning: could not fetch BenchLM data: {e}", file=sys.stderr)

    if args.verbose:
        print(f"Zen catalog: {len(zen_ids)}, Go plan: {len(go_ids)}", file=sys.stderr)
        print(f"Zen pricing rows: {len(zen_pricing)}, Go pricing rows: {len(go_pricing)}", file=sys.stderr)
        print(f"BenchLM models: {len(bench_items)}", file=sys.stderr)

    data = json.loads(args.output.read_text(encoding="utf-8"))
    run_today = date.today()

    if not args.no_sync:
        desired = build_desired(zen_ids, go_ids, md, mdgo)
        added, changed = reconcile(data, desired, zen_pricing, go_pricing, go_usage, md, mdgo,
                                   dry_run=args.dry_run, today=run_today)
    else:
        added = changed = []

    try:
        or_models = fetch_json(args.openrouter_url)["data"]
    except Exception as e:
        or_models = []
        print(f"Warning: could not fetch OpenRouter catalog: {e}", file=sys.stderr)
    or_added, or_changed = sync_openrouter(data["models"], or_models, dry_run=args.dry_run, today=run_today)
    try:
        or_category = fetch_json(args.openrouter_category_url)["data"]
    except Exception as e:
        or_category = []
        print(f"Warning: could not fetch OpenRouter category list: {e}", file=sys.stderr)
    or_gap = check_openrouter_coverage(or_category)
    added = list(added) + or_added
    changed = list(changed) + or_changed
    url_changed = backfill_known_urls(data["models"], dry_run=args.dry_run)
    bench_changed = merge_benchmarks(data["models"], bench_items, dry_run=args.dry_run)
    bench_changed += apply_bench_overrides(data["models"], dry_run=args.dry_run)
    bench_changed += inherit_benchmarks(data["models"], bench_items, dry_run=args.dry_run)
    bench_changed += apply_uncertain_bench_overrides(data["models"], dry_run=args.dry_run)
    bench_changed += cross_copy_benchmarks(data["models"], dry_run=args.dry_run)
    na_changed = apply_na_flags(data["models"], md, mdgo,
                                catalog_ids=list(zen_ids) + list(go_ids),
                                zen_ids=zen_ids, go_ids=go_ids,
                                split_ids=split_row_ids(data["models"]),
                                dry_run=args.dry_run, today=run_today)
    new_expired = prune_new_flags(data["models"], run_today, dry_run=args.dry_run)
    rank_changed = compute_model_ranks(data["models"], dry_run=args.dry_run)
    # Every run, so the per-suite ranks follow any change to the model list or scores.
    rank_changed += compute_bench_ranks(data["models"], dry_run=args.dry_run)

    if changed:
        print(f"\n{len(changed)} price/plan update(s):" + (" (dry-run)" if args.dry_run else ""), file=sys.stderr)
        for name, updates in changed:
            print(f"  {name:34} {updates}", file=sys.stderr)
    if bench_changed:
        print(f"\n{len(bench_changed)} benchmark update(s):" + (" (dry-run)" if args.dry_run else ""), file=sys.stderr)
        for field, name, old, new in bench_changed:
            print(f"  {field:10} {name:34} {old} -> {new}", file=sys.stderr)
    if rank_changed:
        print(f"\n{len(rank_changed)} rank update(s):" + (" (dry-run)" if args.dry_run else ""), file=sys.stderr)
        for name, old, new in rank_changed[:10]:
            print(f"  {'rank':10} {name:34} {old} -> {new}", file=sys.stderr)
        if len(rank_changed) > 10:
            print(f"  ... and {len(rank_changed) - 10} more", file=sys.stderr)
    if na_changed:
        print(f"\n{len(na_changed)} availability update(s):" + (" (dry-run)" if args.dry_run else ""), file=sys.stderr)
        for name, kind in na_changed:
            label = {"flag": "-> (N.A.)", "unflag": "-> available", "backfill": "-> (N.A.) [recorded naSince]"}[kind]
            print(f"  {name:34} {label}", file=sys.stderr)
    if url_changed:
        print(f"\n{len(url_changed)} model link update(s):" + (" (dry-run)" if args.dry_run else ""), file=sys.stderr)
        for field, name, old, new in url_changed:
            print(f"  {field:10} {name:34} {new}", file=sys.stderr)
    if added:
        print(f"\n{len(added)} model(s) to add:" if args.dry_run else f"\n{len(added)} model(s) added:", file=sys.stderr)
        for name, i in added:
            print(f"  + {name:34} ({i})", file=sys.stderr)
    if new_expired:
        print(f"\n{len(new_expired)} New badge(s) expired:" + (" (dry-run)" if args.dry_run else ""), file=sys.stderr)
        for name in new_expired:
            print(f"  - {name:34} (addedOn dropped)", file=sys.stderr)
    if or_gap:
        print(f"\n{len(or_gap)} OpenRouter Programming-category model(s) missing from OPENROUTER_DISPLAY:", file=sys.stderr)
        for oid, name in or_gap:
            print(f"  ! {name:34} ({oid})", file=sys.stderr)
        print("    Add to OPENROUTER_DISPLAY (+ OPENROUTER_PARAMS), or to OPENROUTER_EXCLUDED with a reason.", file=sys.stderr)
        print("    Ranked top-20 API slice only — a full sweep means scrolling the category page (see AGENTS.md).", file=sys.stderr)

    if not (changed or added or bench_changed or na_changed or new_expired or rank_changed or url_changed):
        print("\nCatalog, prices and benchmarks in sync (no changes).", file=sys.stderr)

    if not args.dry_run and (changed or added or bench_changed or na_changed or new_expired or rank_changed or url_changed):
        today = date.today().isoformat()
        data["source"] = f"OpenCode Zen pricing (OpenCode model registry / Zen pricing page), retrieved {today}"
        data["goSource"] = f"OpenCode Go plan (https://opencode.ai/zen/go/v1/models), retrieved {today}"
        data["benchmarkPro"] = f"SWE-bench Pro (Scale AI), via {DEFAULT_BENCHLM_URL}, retrieved {today}"
        data["benchmarkTerminal2"] = f"Terminal-Bench 2 (Laude Institute), via {DEFAULT_BENCHLM_URL}, retrieved {today}"
        data["benchmarkTerminal4"] = f"Terminal-Bench 4 (Laude Institute), via {DEFAULT_BENCHLM_URL}, retrieved {today}"
        data.pop("benchmarkTerminal", None)
        data["benchmarkDeepSwe"] = f"DeepSWE (Datacurve), via {DEFAULT_BENCHLM_URL}, retrieved {today}"
        data["benchmarkBugHunt"] = f"Bug Hunt Bench (Product Compass) planted bugs fixed out of 105, via {DEFAULT_BENCHLM_URL} and https://bughunt.productcompass.pm/data/benchmark.json, retrieved {today}"
        data["benchmarkFrontierCode2"] = f"FrontierCode 2.0 (Cognition) mergeability score, via {DEFAULT_BENCHLM_URL}, retrieved {today}"
        data["rankingSource"] = f"Composite log-odds latent skill with 2-parameter Mean-Sigma equating and conservative Bayesian LCB, computed {today}"
        args.output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"\nWrote {args.output}", file=sys.stderr)
    elif args.dry_run:
        print("\nDry-run: no file written.", file=sys.stderr)
    else:
        print("\nNo changes to write.", file=sys.stderr)

    if not args.dry_run:
        index_path = args.output.parent / "index.html"
        if update_checked_date(index_path, date.today()):
            print(f"Updated 'Checked' date in {index_path}", file=sys.stderr)

if __name__ == "__main__":
    main()
