#!/usr/bin/env bash
set -euo pipefail

# Example usage. Edit paths before running.
export GOOGLE_API_KEY="${GOOGLE_API_KEY:-}"       # for Gemini page/table repair
export OPENAI_API_KEY="${OPENAI_API_KEY:-}"       # for GPT fallback formula repair
# export OPENAI_BASE_URL="https://your-compatible-endpoint/v1"

python run_parsefixer.py \
  --image-root /data2/yulekai/OmniDocBench/datasets/DataMFM/images \
  --mineru-model-path /data2/yulekai/OmniDocBench/models/MinerU2.5-Pro-2604-1.2B \
  --out-root /data2/yulekai/OmniDocBench/outputs/parsefixer/run_full \
  --page-model-provider gemini \
  --table-model-provider gemini \
  --formula-model-provider openai \
  --resume true
