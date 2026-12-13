"""A testable extrapolation of like-for-like supplier observations, never a market feed."""
from datetime import date
from statistics import mean, median


def trend(observations, when):
    xs = [(d - observations[0][0]).days for d, _ in observations]
    ys = [p for _, p in observations]
    mx, my = mean(xs), mean(ys)
    denominator = sum((x-mx)**2 for x in xs)
    if not denominator:
        return ys[-1]
    slope = sum((x-mx)*(y-my) for x, y in zip(xs, ys)) / denominator
    return max(1, round(my + slope * ((when-observations[0][0]).days-mx)))


def forecast(rows, today, horizon):
    points = [(date.fromisoformat(r["observed_on"]), r["unit_cents"]) for r in rows]
    result = {"horizon_days": horizon, "observations": len(points), "status": "insufficient", "model": None,
              "last_date": points[-1][0].isoformat() if points else None}
    if not points or len(points) < 6 or (points[-1][0]-points[0][0]).days < 28:
        return result
    age = (today-points[-1][0]).days
    if age > 45:
        return {**result, "status": "stale"}
    # Walk forward on held-out dates. No future data or mixed suppliers enter predictions.
    naive_errors, trend_errors, horizons = [], [], []
    for j in range(3, len(points)):
        d, actual = points[j]
        if (d-points[j-1][0]).days > 90:
            continue
        naive_errors.append(abs(actual-points[j-1][1]))
        trend_errors.append(abs(actual-trend(points[:j], d)))
        horizons.append((d-points[j-1][0]).days)
    if len(naive_errors) < 3:
        return result
    naive_mae, trend_mae = mean(naive_errors), mean(trend_errors)
    # Avoid overfitting or extrapolating well beyond validated time gaps.
    use_trend = len(points) >= 8 and trend_mae < naive_mae * .8 and horizon + age <= 2 * median(horizons)
    target = date.fromordinal(today.toordinal()+horizon)
    last = points[-1][1]
    value = trend(points, target) if use_trend else last
    mae = trend_mae if use_trend else naive_mae
    return {**result, "status": "available", "model": "trend" if use_trend else "last_quote",
            "forecast_date": target.isoformat(), "estimate_cents": value, "last_cents": last,
            "holdouts": len(horizons), "mae_cents": round(mae), "median_test_gap_days": round(median(horizons)),
            "recent_low_cents": min(x[1] for x in points[-6:]), "recent_high_cents": max(x[1] for x in points[-6:])}
