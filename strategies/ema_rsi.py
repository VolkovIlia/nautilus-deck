"""Local trusted strategy example. No network or broker calls."""


def decide(bar, fast, slow, rsi, prior_upper):
    return fast > slow and rsi < 65, fast < slow or rsi > 75
