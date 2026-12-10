def format_duration(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    _, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{minutes:02}:{seconds:02}"
