def calculate_prorated_subscription(base_price: float, days_active: int, total_days: int) -> float:
    """Calculate subscription billing proration without any test coverage."""
    if total_days <= 0:
        return 0.0
    daily_rate = base_price / total_days
    return round(daily_rate * days_active, 2)
