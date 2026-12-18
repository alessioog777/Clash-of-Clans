"""ASCII and OpenCV PNG renderers for Home Village layouts."""

from functools import lru_cache
from pathlib import Path

from cocdata import GameData, load_game_data
from coclayout.coverage import compute_coverage_map
from coclayout.models import GRID_SIZE, Layout
from coclayout.scoring import KEY_DEFENSE_IDS, STORAGE_IDS, score_layout

_SHORT_LABELS: dict[str, str] = {
    "town_hall": "TH",
    "clan_castle": "CC",
    "eagle_artillery": "EA",
    "monolith": "MN",
    "scattershot": "SC",
    "inferno_tower": "IT",
    "spell_tower": "ST",
    "x_bow": "XB",
    "air_defense": "AD",
    "wizard_tower": "WT",
    "bomb_tower": "BT",
    "archer_tower": "AT",
    "cannon": "CN",
    "mortar": "MT",
    "hidden_tesla": "HT",
    "air_sweeper": "AS",
    "builder_hut": "BH",
    "multi_archer_tower": "MA",
    "ricochet_cannon": "RC",
    "multi_gear_tower": "MG",
    "firespitter": "FS",
    "gold_storage": "GS",
    "elixir_storage": "ES",
    "dark_elixir_storage": "DE",
    "gold_mine": "GM",
    "elixir_collector": "EC",
    "dark_elixir_drill": "DD",
    "army_camp": "AC",
    "laboratory": "LB",
    "hero_hall": "HH",
    "blacksmith": "BS",
    "workshop": "WS",
    "pet_house": "PH",
    "giant_bomb": "GB",
    "giga_bomb": "GG",
    "seeking_air_mine": "SM",
    "air_bomb": "AB",
    "spring_trap": "SP",
    "tornado_trap": "TT",
    "skeleton_trap": "SK",
    "bomb": "B",
}


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


def _ascii_char(entity_id: str, gd: GameData) -> str:
    if entity_id == "town_hall":
        return "T"
    if entity_id == "clan_castle":
        return "C"
    if entity_id in STORAGE_IDS:
        return "S"
    if entity_id in KEY_DEFENSE_IDS:
        return "D"
    if entity_id in gd.traps:
        return "t"
    if entity_id in gd.buildings and gd.buildings[entity_id].category == "defense":
        return "d"
    return "R"


def render_ascii(layout: Layout, game_data: GameData | None = None) -> str:
    """Render a 44x44 ASCII map of ``layout`` with a compact legend."""
    gd = _default_game_data() if game_data is None else game_data
    canvas = [["." for _ in range(GRID_SIZE)] for _ in range(GRID_SIZE)]

    for wx, wy in layout.walls:
        canvas[wy][wx] = "#"

    for p in layout.placements:
        ch = _ascii_char(p.entity_id, gd)
        fp = (
            gd.buildings[p.entity_id].footprint
            if p.entity_id in gd.buildings
            else gd.traps[p.entity_id].footprint
        )
        for dy in range(fp[1]):
            for dx in range(fp[0]):
                canvas[p.y + dy][p.x + dx] = ch

    header = (
        f"TH{layout.town_hall_level} {layout.mode.upper()} "
        f"(walls={len(layout.walls)}, seed={layout.seed})"
    )
    legend = "Legend: T=TH C=CC S=Storage D=KeyDef d=Def t=Trap R=Resource/Army #=Wall .=Empty"
    lines = [header, legend, "+" + "-" * GRID_SIZE + "+"]
    lines.extend("|" + "".join(row) + "|" for row in canvas)
    lines.append("+" + "-" * GRID_SIZE + "+")
    return "\n".join(lines)


def _bgr_color(entity_id: str, gd: GameData) -> tuple[int, int, int]:
    if entity_id == "town_hall":
        return (40, 190, 245)  # Gold
    if entity_id == "clan_castle":
        return (230, 175, 60)  # Sky blue
    if entity_id == "dark_elixir_storage":
        return (120, 40, 120)  # Deep purple
    if entity_id == "gold_storage":
        return (30, 215, 255)  # Bright yellow
    if entity_id == "elixir_storage":
        return (210, 75, 220)  # Magenta
    if entity_id in KEY_DEFENSE_IDS:
        return (55, 65, 215)  # Crimson
    if entity_id in gd.traps:
        return (40, 140, 240)  # Orange
    if entity_id in gd.buildings and gd.buildings[entity_id].category == "defense":
        return (90, 110, 195)  # Coral red
    return (110, 165, 95)  # Muted green (army/resource/trash)


def render_png(
    layout: Layout,
    output_path: Path | str,
    *,
    game_data: GameData | None = None,
    show_heatmap: bool = True,
    tile_px: int = 20,
) -> Path:
    """Render ``layout`` to a PNG image using OpenCV with coverage heatmap and score sidebar."""
    import cv2
    import numpy as np

    gd = _default_game_data() if game_data is None else game_data
    cov = compute_coverage_map(layout, gd)
    breakdown = score_layout(layout, game_data=gd, coverage=cov)

    map_px = GRID_SIZE * tile_px
    side_w = 340
    img = np.full((map_px, map_px + side_w, 3), (38, 62, 34), dtype=np.uint8)
    img[:, map_px:] = (28, 30, 34)

    # Optional subtle defense coverage heatmap background.
    if show_heatmap:
        max_dps = max(
            1.0,
            max(
                cov.ground_dps[y][x] + cov.air_dps[y][x]
                for y in range(GRID_SIZE)
                for x in range(GRID_SIZE)
            ),
        )
        for y in range(GRID_SIZE):
            for x in range(GRID_SIZE):
                ratio = (cov.ground_dps[y][x] + cov.air_dps[y][x]) / max_dps
                r_c = int(38 + 90 * ratio)
                g_c = int(66 + 45 * (1.0 - abs(ratio - 0.5) * 2.0))
                b_c = int(34 + 25 * (1.0 - ratio))
                x0, y0 = x * tile_px, y * tile_px
                img[y0 : y0 + tile_px, x0 : x0 + tile_px] = (b_c, g_c, r_c)

    # Subtle grid lines.
    for i in range(GRID_SIZE + 1):
        p = i * tile_px
        cv2.line(img, (p, 0), (p, map_px - 1), (52, 74, 48), 1)
        cv2.line(img, (0, p), (map_px - 1, p), (52, 74, 48), 1)

    # Draw walls.
    for wx, wy in layout.walls:
        x0, y0 = wx * tile_px + 1, wy * tile_px + 1
        x1, y1 = (wx + 1) * tile_px - 2, (wy + 1) * tile_px - 2
        cv2.rectangle(img, (x0, y0), (x1, y1), (185, 190, 195), -1)
        cv2.rectangle(img, (x0, y0), (x1, y1), (90, 95, 100), 1)

    # Draw buildings and traps.
    font = cv2.FONT_HERSHEY_SIMPLEX
    for p in layout.placements:
        fp = (
            gd.buildings[p.entity_id].footprint
            if p.entity_id in gd.buildings
            else gd.traps[p.entity_id].footprint
        )
        x0, y0 = p.x * tile_px + 2, p.y * tile_px + 2
        x1, y1 = (p.x + fp[0]) * tile_px - 2, (p.y + fp[1]) * tile_px - 2
        color = _bgr_color(p.entity_id, gd)
        cv2.rectangle(img, (x0, y0), (x1, y1), color, -1)
        cv2.rectangle(img, (x0, y0), (x1, y1), (20, 20, 20), 1)
        label = _SHORT_LABELS.get(p.entity_id, p.entity_id[:2].upper())
        scale = 0.34 if fp[0] == 1 else 0.45
        (tw, th_t), _ = cv2.getTextSize(label, font, scale, 1)
        tx = x0 + max(1, (x1 - x0 - tw) // 2)
        ty = y0 + max(th_t + 1, (y1 - y0 + th_t) // 2)
        cv2.putText(img, label, (tx, ty), font, scale, (15, 15, 15), 1, cv2.LINE_AA)

    # Sidebar: title, total score, weighted terms, and key metrics.
    sx = map_px + 16
    cv2.putText(
        img,
        f"TH{layout.town_hall_level} {layout.mode.upper()} LAYOUT",
        (sx, 36),
        font,
        0.72,
        (240, 240, 240),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        img,
        f"Total Score: {breakdown.total:.2f} / 100",
        (sx, 68),
        font,
        0.62,
        (90, 230, 160),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        img,
        f"Seed: {layout.seed}  Walls: {len(layout.walls)}",
        (sx, 96),
        font,
        0.48,
        (185, 190, 200),
        1,
        cv2.LINE_AA,
    )

    y_cur = 134
    cv2.putText(
        img,
        "Score Terms (weighted | raw):",
        (sx, y_cur),
        font,
        0.50,
        (220, 220, 220),
        1,
        cv2.LINE_AA,
    )
    y_cur += 26
    for k, weighted in breakdown.terms.items():
        raw = breakdown.raw_scores[k]
        cv2.putText(
            img,
            f"{k[:21]:21s} {weighted:5.1f} ({raw:4.0f})",
            (sx, y_cur),
            font,
            0.42,
            (205, 210, 215),
            1,
            cv2.LINE_AA,
        )
        y_cur += 22

    y_cur += 16
    cv2.putText(img, "Key Metrics:", (sx, y_cur), font, 0.50, (220, 220, 220), 1, cv2.LINE_AA)
    y_cur += 24
    for mk in (
        "town_hall_wall_layers",
        "town_hall_edge_distance",
        "mean_storage_wall_layers",
        "closed_compartments",
        "max_wall_layers",
        "interior_red_line_holes",
        "mean_ground_defenses_in_range",
        "mean_air_defenses_in_range",
    ):
        cv2.putText(
            img,
            f"{mk[:23]:23s}: {breakdown.raw_metrics[mk]}",
            (sx, y_cur),
            font,
            0.40,
            (180, 200, 220),
            1,
            cv2.LINE_AA,
        )
        y_cur += 20

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ok = cv2.imwrite(str(out), img)
    if not ok:
        raise OSError(f"Failed to write layout PNG to {out}")
    return out
