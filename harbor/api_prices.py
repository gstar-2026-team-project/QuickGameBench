"""Prices, for leaderboard costs of solvers that record no cost of their own.

API prices are USD per million tokens: input, cached input, output. For solvers that run on a subscription, they are standard
short-context rates (up to 272K input tokens per request), from https://developers.openai.com/api/docs/pricing on 2026-11-24.
An open model, which the team runs on its own GPU, costs the lower of two prices, game by game: its tokens at the API price of the
cheapest provider that serves it per token, of Fireworks, Baseten, DeepInfra and Prime Intellect, at the provider's standard tier,
and the GPU's time. Their API prices are from https://fireworks.ai/models, https://www.baseten.co/pricing/,
https://deepinfra.com/pricing and, for Prime Intellect, https://openrouter.ai/api/v1/models/qwen/qwen3.5-9b/endpoints on
2026-12-14, with cached input at the provider's cached rate where it lists one, and else at its input price. A provider's library
can list a model it serves only on GPUs rented by the hour, as Fireworks lists Qwen3.5-9B, Qwen4-35B-A3B and Nemotron 3 Nano Omni:
those prices are not per token.
Every image a model sees is input tokens, as the trial counts them.
GPU prices are USD per hour of the GPU: $4.50 for an H100, and the same for rtx's RTX PRO 6000, Google Cloud's on-demand price
for g4-standard-48, one RTX PRO 6000 ($4.49993 an hour in us-central1, from
https://cloud.google.com/products/compute/pricing/accelerator-optimized on 2026-12-06). Their jobs run one game at a time,
so a game holds the whole GPU while its agent runs, and costs that time at the GPU's price.
"""

PRICES = {
    "gpt-6.2-sol": (2.00, 0.10, 10.00),
    "gpt-6.3-astra": (8.00, 0.40, 40.00),  # from the same page on 2026-12-12
    "gpt-6.2-astra": (8.00, 0.40, 40.00),
    "gpt-6.1-terra": (1.00, 0.05, 5.00),
    "gpt-6-luna": (0.10, 0.01, 0.50),
    # Open models a provider serves per token. No provider does Qwen3.5-0.8B, Nemotron 3 Nano Omni or the team's own Qwen4 models.
    "Qwen/Qwen3.5-9B": (0.085, 0.0765, 0.125),  # Prime Intellect's, whose cached rate is nine tenths of its input price
    "Qwen/Qwen4-35B-A3B-FP8": (0.06, 0.003, 0.36),  # DeepInfra's Qwen4-35B-A3B
    "thinkingmachines/Inkling-2-Mini": (0.15, 0.015, 0.50),  # Fireworks', serverless
    "baselabs/mammoth-1": (0.10, 0.10, 0.00),  # Baseten's, which prices only its input: a decision model writes no tokens
}

H100 = 4.50
RTX_PRO_6000 = 4.50
GPU_PRICES = {
    "Qwen/Qwen3.5-0.8B": RTX_PRO_6000,
    "Qwen/Qwen3.5-9B": RTX_PRO_6000,
    "Qwen/Qwen4-35B-A3B-FP8": RTX_PRO_6000,
    "thinkingmachines/Inkling-2-Mini": RTX_PRO_6000,
    "baselabs/mammoth-1": RTX_PRO_6000,
    "nvidia/Nemotron-3-Nano-Omni-30B-A3B-Reasoning-BF16": RTX_PRO_6000,
    "Qwen/Qwen4-35B-A3B-qgb-grpo-s8": H100,  # ran on an H200, priced as the H100 the others are, to compare like with like
}


def cost_usd(model: str, input_tokens: int, cached_tokens: int, output_tokens: int, seconds: float) -> float | None:
    """Input tokens include the cached ones, as in OpenAI's usage records, and seconds is how long the agent ran, for a model on a GPU.
    The lower of the model's prices here, or None for a model with none."""
    costs = []
    if model in PRICES:
        price_in, price_cached, price_out = PRICES[model]
        costs.append(((input_tokens - cached_tokens) * price_in + cached_tokens * price_cached + output_tokens * price_out) / 1e6)
    if model in GPU_PRICES:
        costs.append(seconds * GPU_PRICES[model] / 3600)
    return min(costs) if costs else None
