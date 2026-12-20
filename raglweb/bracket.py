"""RAGL S18 playoff bracket.

The bracket is described as a small graph of slots: a match fills the slots of
later matches with its winner (and, for semi finals, its loser).  Results are
taken from the same ``playoff_outcomes`` records used by the existing playoff
tables, so the bracket stays in sync as replays are added.
"""

from copy import deepcopy

from .playoffs import _extract_records

# Geometry of a single match box.  Kept here so links can be drawn against the
# same coordinates that the template uses.
BOX_WIDTH = 220
BOX_HEIGHT = 76
ROW_Y = (34, 58)

DEFAULT_BRACKET = {
    "width": 1080,
    "height": 570,
    # Slots that must never be seeded directly: they are filled by earlier matches.
    "derived_slots": [
        "Masters 3",
        "Masters 4",
        "S1",
        "S2",
        "S3",
        "S4",
        "F1",
        "F2",
        "B1",
        "B2",
    ],
    "slot_labels": {
        "TB1": "Tiebreaker 1",
        "TB2": "Tiebreaker 2",
        "Masters 3": "Winner TB",
        "Masters 4": "Loser TB",
        "S1": "Winner QF1",
        "S2": "Winner QF2",
        "S3": "Winner QF3",
        "S4": "Winner QF4",
        "F1": "Winner SF1",
        "F2": "Winner SF2",
        "B1": "Loser SF1",
        "B2": "Loser SF2",
    },
    "rounds": [
        {
            "id": "TB",
            "label": "Masters 3rd Place Tiebreaker",
            "short_label": "Tiebreaker",
            "bestof": 3,
            "layout": {"x": 20, "y": 280},
            "matches": [
                {
                    "id": "TB",
                    "slots": ["TB1", "TB2"],
                    "winner_slot": "Masters 3",
                    "loser_slot": "Masters 4",
                },
            ],
        },
        {
            "id": "QF",
            "label": "Quarter Finals",
            "short_label": "Quarter Finals",
            "bestof": 7,
            "layout": {"x": 280, "y": 20, "dy": 120},
            "matches": [
                {"id": "QF1", "slots": ["Masters 1", "Recruits 1"], "winner_slot": "S1"},
                {"id": "QF2", "slots": ["Masters 4", "Masters 5"], "winner_slot": "S2"},
                {"id": "QF3", "slots": ["Masters 3", "Minions 1"], "winner_slot": "S3"},
                {"id": "QF4", "slots": ["Masters 2", "Minions 2"], "winner_slot": "S4"},
            ],
        },
        {
            "id": "SF",
            "label": "Semi Finals",
            "short_label": "Semi Finals",
            "bestof": 7,
            "layout": {"x": 550, "y": 80, "dy": 240},
            "matches": [
                {
                    "id": "SF1",
                    "slots": ["S1", "S2"],
                    "winner_slot": "F1",
                    "loser_slot": "B1",
                },
                {
                    "id": "SF2",
                    "slots": ["S3", "S4"],
                    "winner_slot": "F2",
                    "loser_slot": "B2",
                },
            ],
        },
        {
            "id": "BR",
            "label": "Bronze Match",
            "short_label": "Bronze Match",
            "bestof": 7,
            "layout": {"x": 820, "y": 420},
            "matches": [
                {"id": "BR", "slots": ["B1", "B2"]},
            ],
        },
        {
            "id": "F",
            "label": "Final",
            "short_label": "Final",
            "bestof": 7,
            "layout": {"x": 820, "y": 180},
            "matches": [
                {"id": "F", "slots": ["F1", "F2"]},
            ],
        },
    ],
    "links": [
        {"from": "TB", "to": "QF3", "row": 0},
        {"from": "TB", "to": "QF2", "row": 0, "kind": "loser"},
        {"from": "QF1", "to": "SF1", "row": 0},
        {"from": "QF2", "to": "SF1", "row": 1},
        {"from": "QF3", "to": "SF2", "row": 0},
        {"from": "QF4", "to": "SF2", "row": 1},
        {"from": "SF1", "to": "F", "row": 0},
        {"from": "SF2", "to": "F", "row": 1},
        {"from": "SF1", "to": "BR", "row": 0, "kind": "loser"},
        {"from": "SF2", "to": "BR", "row": 1, "kind": "loser"},
    ],
}


def _player_dict(player):
    if not player:
        return None
    profile_id, name = player
    return {"id": profile_id, "name": name or f"Player {profile_id}"}


def _link_path(source, target, row):
    x1 = source["x"] + BOX_WIDTH
    y1 = source["y"] + BOX_HEIGHT / 2
    x2 = target["x"]
    y2 = target["y"] + ROW_Y[row]
    mid = x1 + (x2 - x1) / 2
    return f"M {x1:g} {y1:g} H {mid:g} V {y2:g} H {x2:g}"


def build_bracket(outcomes, seeds, spec=None):
    """Resolve a bracket spec against playoff outcomes.

    ``outcomes`` items need ``profile_pair`` and ``replay_hash`` attributes
    (see :class:`raglweb.playoffs.PlayoffOutcome`).  ``seeds`` maps slot names
    such as ``Masters 1`` or ``TB1`` to ``(profile_id, name)`` tuples.
    """
    spec = deepcopy(spec or DEFAULT_BRACKET)
    records = list(outcomes)
    slots = dict(seeds)
    for slot in spec.get("derived_slots", []):
        slots.pop(slot, None)
    slot_labels = spec.get("slot_labels", {})
    matches = []

    for group in spec["rounds"]:
        layout = group.get("layout", {})
        bestof = group.get("bestof", 3)
        win_score = bestof // 2 + 1
        for index, definition in enumerate(group["matches"]):
            source_slots = definition["slots"]
            players = [slots.get(source_slots[0]), slots.get(source_slots[1])]
            score = [0, 0]
            replays = []

            if all(players):
                score[0], score[1], consumed = _extract_records(records, players[0][0], players[1][0], bestof)
                replays = [record.replay_hash for record in consumed if record.replay_hash]

            winner_index = None
            if win_score in score:
                winner_index = 0 if score[0] == win_score else 1

            match = {
                "id": definition["id"],
                "round_label": group["label"],
                "round_short": group.get("short_label", group["label"]),
                "bestof": bestof,
                "x": layout.get("x", 20),
                "y": layout.get("y", 20) + index * layout.get("dy", 100),
                "width": BOX_WIDTH,
                "height": BOX_HEIGHT,
                "row_y": ROW_Y,
                "slot0": source_slots[0],
                "slot1": source_slots[1],
                "slot0_display": slot_labels.get(source_slots[0], source_slots[0]),
                "slot1_display": slot_labels.get(source_slots[1], source_slots[1]),
                "player0": _player_dict(players[0]),
                "player1": _player_dict(players[1]),
                "score0": score[0],
                "score1": score[1],
                "has_result": winner_index is not None,
                "winner_index": winner_index,
                "replays": replays,
                "feeds": [],
            }

            if winner_index is not None:
                winner = players[winner_index]
                loser = players[1 - winner_index]
                if definition.get("winner_slot"):
                    slots[definition["winner_slot"]] = winner
                    match["feeds"].append({"row": None, "kind": "winner", "from": definition["id"]})
                if definition.get("loser_slot"):
                    slots[definition["loser_slot"]] = loser
                    match["feeds"].append({"row": None, "kind": "loser", "from": definition["id"]})

            names = [p[1] if p else match[f"slot{idx}_display"] for idx, p in enumerate(players)]
            if winner_index is None:
                match["result_text"] = f"{match['id']}: no result yet"
            else:
                match["result_text"] = f"{match['id']}: {names[0]} {score[0]} - {score[1]} {names[1]}"
            matches.append(match)

    by_id = {match["id"]: match for match in matches}
    links = []
    for link in spec.get("links", []):
        source = by_id.get(link["from"])
        target = by_id.get(link["to"])
        if not source or not target:
            continue
        kind = link.get("kind", "winner")
        links.append(
            {
                "from": source["id"],
                "kind": kind,
                "d": _link_path(source, target, link.get("row", 0)),
            }
        )

    # Attach the target row to each feed so the browser can update downstream
    # placeholders when a match is revealed.
    for link in spec.get("links", []):
        for match in matches:
            for feed in match["feeds"]:
                if feed["from"] == link["from"] and feed["kind"] == link.get("kind", "winner"):
                    feed["row"] = f"{link['to']}:{link.get('row', 0)}"

    return {
        "width": spec.get("width", 1080),
        "height": spec.get("height", 570),
        "matches": matches,
        "links": links,
    }
