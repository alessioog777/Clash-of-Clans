"""Additional daily_report tests for Dec 21 findings (walls, items, restarts, timeline)."""

from cocplan.daily_report import analyze_log_lines, format_daily_report_de


def test_wall_menu_paid_magic_items_and_game_restarts():
    lines = [
        # Wall paid via upgrade_paid (gold) and menu_paid (elixir + paired menu_end wall)
        "2026-12-21 08:00:00,000 INFO cocbot.upgrade: event=upgrade_paid "
        "resource=gold price=250000 wall=w1 gold=13750000",
        "2026-12-21 08:01:00,000 INFO cocbot.upgrade: event=menu_paid "
        "resource=elixir price=250000 item=wall elixir=13750000",
        "2026-12-21 08:02:00,000 INFO cocbot.upgrade: event=menu_paid "
        "resource=gold price=500000 builders=4 gold=13250000",
        "2026-12-21 08:02:04,000 INFO cocbot.upgrade: event=menu_end "
        "status=done item=wall price=500000 spent=500000 taps=7 reason=-",
        # Magic items (real format from 21.12.)
        "2026-12-21 08:10:00,000 WARNING cocbot.items: event=items_result "
        "what=power_potion status=unknown - after Use the backpack did not return",
        "2026-12-21 08:15:00,000 INFO cocbot.items: event=items_result "
        "what=power_potion status=used",
        "2026-12-21 08:20:00,000 INFO cocbot.items: event=items_result "
        "what=resource_potion status=nothing",
        # New known events (must produce zero unknown_events)
        "2026-12-21 08:25:00,000 INFO cocbot.menu: event=menu_back_retry attempt=1",
        "2026-12-21 08:26:00,000 INFO cocbot.upgrade: event=upgrade_idle_backoff wait_s=300",
        "2026-12-21 08:27:00,000 INFO cocbot.army: event=army_heroes ready=3",
        "2026-12-21 08:28:00,000 INFO cocbot.attack: event=attack_plan_chosen plan=dragons",
        # Game restarts
        "2026-12-21 08:30:12,000 WARNING cocbot.supervisor: event=game_restart "
        "why=dialog_stuck screen=disconnected restarts=1/3",
        "2026-12-21 09:05:44,000 WARNING cocbot.supervisor: event=game_restart "
        "why=frozen screen=unknown restarts=2/3",
    ]
    rep = analyze_log_lines(lines)
    assert rep.unknown_events == {}

    # 3 wall upgrades: 250k + 500k Gold = 750k Gold, 250k Elixir; 0 non-wall menu purchases
    assert rep.upgrades.wall_done == 3
    assert rep.upgrades.menu_done == 0
    assert rep.upgrades.wall_spent["gold"] == 750_000
    assert rep.upgrades.wall_spent["elixir"] == 250_000

    by_item = {m.item: m for m in rep.magic_items}
    assert by_item["power_potion"].used == 1
    assert by_item["power_potion"].unknown == 1
    assert by_item["power_potion"].nothing == 0
    assert by_item["resource_potion"].nothing == 1

    assert len(rep.game_restarts) == 2
    assert rep.game_restarts[0].why == "dialog_stuck"
    assert rep.game_restarts[0].screen == "disconnected"
    assert rep.game_restarts[0].restarts == "1/3"

    txt = format_daily_report_de(rep)
    assert "Spiel-Neustarts: 2" in txt
    assert "Zeitleiste (Eskalationen, Spiel-Neustarts, Wiederherstellungen):" in txt
    assert "[08:30:12] game_restart: dialog_stuck (screen=disconnected, 1/3)" in txt
    assert "--- Magische Gegenstände ---" in txt
    assert "power_potion: 1 benutzt | 1 unklar | 0 nichts zu tun" in txt
    assert "Mauern: 3 erledigt, 0 übersprungen | Kosten: 750 000 Gold, 250 000 Elixier" in txt


def test_real_dec21_findings_short_disconnects_all_purchases_wall_skips_timeline_and_other_items():
    lines: list[str] = []
    # a) 3 short (<30s) disconnect incidents (2s each) + 1 long (90s) incident
    for i in range(3):
        sec = i * 10
        lines.append(
            f"2026-12-21 08:00:{sec:02d},000 INFO cocbot.supervisor: "
            "event=screen screen=disconnected score=1.0"
        )
        lines.append(
            f"2026-12-21 08:00:{sec + 2:02d},000 INFO cocbot.supervisor: "
            "event=screen screen=village score=0.99"
        )
    lines.append(
        "2026-12-21 08:01:00,000 INFO cocbot.supervisor: event=screen screen=disconnected score=1.0"
    )
    lines.append(
        "2026-12-21 08:02:30,000 INFO cocbot.supervisor: event=screen screen=village score=0.99"
    )

    # b) 13 menu purchases -> ALL 13 must appear in output (no [:10] truncation)
    for idx in range(1, 14):
        lines.append(
            f"2026-12-21 08:{10 + idx:02d}:00,000 INFO cocbot.upgrade: "
            f"event=menu_paid resource=gold price=100000 item=item_{idx:02d}"
        )

    # c) Wall skips grouped by reason
    for m in range(3):
        lines.append(
            f"2026-12-21 08:30:0{m},000 INFO cocbot.upgrade: event=upgrade_end "
            'status=skipped resource=gold spent=0 reason="no free builder"'
        )
    for m in range(2):
        lines.append(
            f"2026-12-21 08:31:0{m},000 INFO cocbot.upgrade: event=upgrade_end "
            'status=skipped resource=gold spent=0 reason="wall w1 is at level 13"'
        )

    # d) Interleaved escalation -> game_restart -> recovered timeline
    lines.append(
        "2026-12-21 08:40:00,000 WARNING cocbot.supervisor: event=escalation "
        "symptom=stuck_screen duration_s=120.0 action=restart_game"
    )
    lines.append(
        "2026-12-21 08:40:05,000 WARNING cocbot.supervisor: event=game_restart "
        "why=dialog_stuck screen=disconnected restarts=1/3"
    )
    lines.append(
        "2026-12-21 08:40:20,000 INFO cocbot.supervisor: event=recovered "
        "action=restart_game took_s=15.0"
    )

    # e) All 14 newly added events -> 0 unknown_events
    for ev in (
        "army_hero_upgrading",
        "army_saved",
        "army_selected",
        "army_start",
        "army_tap",
        "army_would_tap",
        "attack_speed",
        "attack_speed_frames",
        "items_confirm",
        "items_treat",
        "items_wait",
        "menu_backoff",
        "menu_frames",
        "menu_row_missed",
    ):
        lines.append(f"2026-12-21 08:45:00,000 INFO cocbot.supervisor: event={ev}")

    # f) power_potion other statuses named explicitly
    for st in ("skipped", "skipped", "skipped", "busy"):
        lines.append(
            f"2026-12-21 08:50:00,000 INFO cocbot.items: "
            f"event=items_result what=power_potion status={st}"
        )

    rep = analyze_log_lines(lines)
    assert rep.unknown_events == {}
    assert rep.upgrades.menu_done == 13
    assert rep.upgrades.wall_skip_reasons == {
        "no free builder": 3,
        "wall w1 is at level 13": 2,
    }

    txt = format_daily_report_de(rep)
    assert "[08:01:00] disconnected: Dauer 1m 30s (1 Ticks)" in txt
    assert "3 kurze Vorfälle unter 30 s, zusammen 6s" in txt
    assert "item_01" in txt and "item_13" in txt
    assert "no free builder: 3×" in txt
    assert "wall w1 is at level 13: 2×" in txt
    pos_esc = txt.index("[08:40:00] escalation:")
    pos_rst = txt.index("[08:40:05] game_restart:")
    pos_rec = txt.index("[08:40:20] recovered:")
    assert pos_esc < pos_rst < pos_rec
    assert (
        "power_potion: 0 benutzt | 0 unklar | 0 nichts zu tun | 4 sonstige (skipped=3, busy=1)"
        in txt
    )
