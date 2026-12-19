from __future__ import annotations


def _bounded_edit_distance(source_units: list[str], target_units: list[str], maximum_distance: int) -> int | None:
    source_length = len(source_units)
    target_length = len(target_units)
    if abs(source_length - target_length) > maximum_distance:
        return None
    unreachable = maximum_distance + 1
    previous_row = {position: position for position in range(min(target_length, maximum_distance) + 1)}
    earlier_row = {}
    for source_position in range(1, source_length + 1):
        current_row = {0: source_position} if source_position <= maximum_distance else {}
        for target_position in range(max(1, source_position - maximum_distance),
                                     min(target_length, source_position + maximum_distance) + 1):
            substitution_cost = source_units[source_position - 1] != target_units[target_position - 1]
            distance = min(previous_row.get(target_position, unreachable) + 1,
                           current_row.get(target_position - 1, unreachable) + 1,
                           previous_row.get(target_position - 1, unreachable) + substitution_cost)
            if (source_position > 1 and target_position > 1
                    and source_units[source_position - 1] == target_units[target_position - 2]
                    and source_units[source_position - 2] == target_units[target_position - 1]):
                distance = min(distance, earlier_row.get(target_position - 2, unreachable) + 1)
            if distance <= maximum_distance:
                current_row[target_position] = distance
        if not current_row:
            return None
        earlier_row, previous_row = previous_row, current_row
    distance = previous_row.get(target_length, unreachable)
    return distance if distance <= maximum_distance else None
