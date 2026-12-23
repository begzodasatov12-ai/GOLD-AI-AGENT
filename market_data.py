"""Market-data interface. Live signals stay disabled until a reliable provider is validated."""

class MarketDataNotConfigured(RuntimeError):
    pass

def get_candles(symbol: str, timeframe: str, limit: int = 200):
    raise MarketDataNotConfigured("XAUUSD data provider is not configured; live signals remain disabled.")
