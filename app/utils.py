import datetime as dt


def mac_epoch_to_dt(value: int) -> dt.datetime:
    """.itl timestamps: seconds since 1904-01-01, local wall clock (no TZ)."""
    return dt.datetime(1904, 1, 1) + dt.timedelta(seconds=value)
