"""Shared month arithmetic."""


def shift_ym(month, delta):
    """Shift 'YYYY-MM' (or a longer ISO date; only the first 7 chars are used) by delta months -> 'YYYY-MM'."""
    year, mon = int(month[:4]), int(month[5:7])
    index = year * 12 + mon - 1 + delta
    return f'{index // 12:04d}-{index % 12 + 1:02d}'
