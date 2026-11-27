def unique_column_names(columns):
    """Keep every positional result column without overwriting duplicate names."""
    names = [str(column) for column in columns]
    reserved = {name.casefold() for name in names}
    seen = set()
    result = []
    for name in names:
        candidate = name
        if candidate.casefold() in seen:
            suffix = 2
            while f'{name}_{suffix}'.casefold() in reserved | seen:
                suffix += 1
            candidate = f'{name}_{suffix}'
        seen.add(candidate.casefold())
        result.append(candidate)
    return result
