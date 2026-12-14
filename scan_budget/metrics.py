COUNTERS = {
    "row_groups": ("query", "total_row_groups_scanned"),
    "bytes_read": ("io", "total_bytes_read"),
}


def extract(profile, requested) -> dict[str, int]:
    values = {}
    for metric in requested:
        if metric not in COUNTERS:
            raise ValueError(f"unknown metric: {metric}")
        section, key = COUNTERS[metric]
        group = profile.get(section) if isinstance(profile, dict) else None
        value = group.get(key) if isinstance(group, dict) else None
        if type(value) is not int or value < 0:
            raise ValueError(
                f"{metric}: missing or invalid profile counter {section}.{key}"
            )
        values[metric] = value
    return values
