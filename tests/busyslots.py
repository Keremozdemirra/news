"""The posting hours and caps of 30 Nov to 24 Dec 2026. The tests of the slot rules replay cases of those days (a lost 07:00 slot, a morning
burst), so they keep the hours the cases happened under; the shipped hours have their own tests (test_pacing.Shipped)."""
SLOTS = {"instagram": [7, 10, 12, 14, 17, 20], "telegram": [7, 9, 10, 12, 13, 15, 17, 19, 21, 22],
         "bluesky": [8, 10, 12, 14, 15, 18, 20, 21], "threads": [9, 11, 13, 14, 16, 19, 20, 22]}
BUSY = {"platform_slots_utc": SLOTS, "platform_daily_max": {"bluesky": 5, "threads": 5, "telegram": 6}, "instagram_feed_daily_max": 6}
