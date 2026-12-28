"""HotkeyWatchdog: recover a silently-dead hook and a stuck combo.

Windows removes a low-level keyboard hook whose callback runs long, and pynput
stops the listener thread on any unhandled callback exception — both leave the
hotkey dead for the session with no signal. The watchdog polls OS ground truth
(the combo's own keys) each tick and rebuilds/heals. Everything is injected, so
the logic is exercised here with no real hook and no OS calls. tick() is driven
directly (the daemon loop just calls it on an interval).
"""
import threading

import pytest
from pynput import keyboard

from rekounts.hotkey_manager import (
    HotkeyManager, HotkeyWatchdog, _Combo, _InlineDispatcher, _key_tokens,
    _pollable_vks, parse_hotkey,
)
from tests.test_hotkey_manager import FakeScheduler, SpyListener


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


def make(reconcile=None):
    state = {"alive": True, "down": False, "active": False}
    calls = {"rebuild": 0, "reconcile": 0}
    clock = Clock()

    def _reconcile():
        calls["reconcile"] += 1
        return False

    wd = HotkeyWatchdog(
        is_alive=lambda: state["alive"],
        combo_down=lambda: state["down"],
        combo_active=lambda: state["active"],
        rebuild=lambda: calls.__setitem__("rebuild", calls["rebuild"] + 1),
        reconcile=reconcile or _reconcile,
        clock=clock, miss_ticks=2, rebuild_cooldown=2.0)
    return wd, state, calls, clock


def _tick(wd, clock, n=1):
    for _ in range(n):
        clock.advance(0.15)
        wd.tick()


# --- no false positives ----------------------------------------------------
def test_a_healthy_held_combo_never_rebuilds():
    wd, state, calls, clock = make()
    state["down"] = True
    state["active"] = True              # the hook saw the press
    _tick(wd, clock, 10)
    assert calls["rebuild"] == 0


def test_mouse_only_activity_never_rebuilds():
    # The combo keys are never down, so there is nothing to detect no matter how
    # long the listener is "silent" — this is why we poll the combo keys and not
    # GetLastInputInfo.
    wd, state, calls, clock = make()
    _tick(wd, clock, 50)
    assert calls["rebuild"] == 0


def test_a_fast_tap_does_not_trip_the_miss_detector():
    # One isolated poll catching keys-down-not-yet-active must not rebuild;
    # detection requires miss_ticks consecutive polls.
    wd, state, calls, clock = make()
    state["down"] = True
    state["active"] = False
    _tick(wd, clock, 1)                 # a single miss
    assert calls["rebuild"] == 0


@pytest.fixture
def manager(monkeypatch):
    monkeypatch.setattr(keyboard, "Listener", SpyListener)
    monkeypatch.setattr(HotkeyWatchdog, "start", lambda self: None)
    clock = Clock()
    mgr = HotkeyManager("ctrl+win", lambda: None, lambda: None,
                        dispatcher=_InlineDispatcher(), clock=clock,
                        key_state=lambda vk: True)
    mgr.start()
    yield mgr, clock
    mgr.stop()


@pytest.mark.parametrize("event", ["press", "release"])
def test_any_hook_event_rules_out_silent_removal_for_the_whole_hold(manager, event):
    mgr, clock = manager
    listener = mgr._listener
    if event == "press":
        # Windows claims Win is down too, but the hook only saw Ctrl.
        listener.on_press(keyboard.Key.ctrl)
    else:
        _tick(mgr._watchdog, clock)
        listener.on_release(keyboard.Key.space)
    assert not mgr._combo.active
    _tick(mgr._watchdog, clock, 100)
    assert mgr._listener is listener


def test_repeated_silent_episodes_back_off_until_any_event(manager):
    mgr, clock = manager
    wd = mgr._watchdog

    def episode(gap):
        mgr._key_state = lambda vk: False
        _tick(wd, clock)
        clock.advance(gap)
        mgr._key_state = lambda vk: True
        previous = mgr._listener
        _tick(wd, clock, 2)
        return mgr._listener is not previous

    assert episode(0)
    assert clock.t < 1
    assert episode(2)
    assert not episode(2)  # cooldown doubled
    assert episode(2)
    assert not episode(4)
    mgr._listener.on_release(keyboard.Key.space)
    assert episode(0)  # evidence of recovery resets even a long cooldown


def test_an_event_resets_the_cooldown_on_the_next_press(manager):
    mgr, clock = manager
    first = mgr._listener
    _tick(mgr._watchdog, clock, 2)
    assert mgr._listener is not first
    second = mgr._listener
    mgr._key_state = lambda vk: False
    second.on_press(keyboard.Key.space)
    _tick(mgr._watchdog, clock)
    mgr._key_state = lambda vk: True
    _tick(mgr._watchdog, clock, 2)
    assert mgr._listener is not second


# --- silent hook removal ---------------------------------------------------
def test_silent_hook_removal_is_detected_and_rebuilt():
    wd, state, calls, clock = make()
    state["down"] = True               # keys physically down...
    state["active"] = False            # ...but the tracker never saw the press
    _tick(wd, clock, 1)
    assert calls["rebuild"] == 0       # 1st miss
    _tick(wd, clock, 1)
    assert calls["rebuild"] == 1       # 2nd miss -> rebuild


def test_rebuild_fires_once_per_key_down_episode():
    wd, state, calls, clock = make()
    state["down"] = True
    state["active"] = False
    _tick(wd, clock, 2)                # rebuild #1
    assert calls["rebuild"] == 1
    _tick(wd, clock, 10)               # keys still down -> no repeat rebuilds
    assert calls["rebuild"] == 1
    # keys come up (episode ends), then a fresh dead press after the cooldown
    state["down"] = False
    _tick(wd, clock, 1)
    state["down"] = True
    clock.advance(3.0)                 # past the 2s cooldown
    _tick(wd, clock, 2)
    assert calls["rebuild"] == 2


def test_rebuild_is_rate_limited_by_the_cooldown():
    wd, state, calls, clock = make()
    state["down"] = True
    state["active"] = False
    _tick(wd, clock, 2)                # rebuild #1
    assert calls["rebuild"] == 1
    state["down"] = False              # end the episode...
    _tick(wd, clock, 1)
    state["down"] = True               # ...and immediately present another dead
    _tick(wd, clock, 2)               # press, still within the cooldown window
    assert calls["rebuild"] == 1       # suppressed


# --- dead listener thread (a callback raised) ------------------------------
def test_dead_listener_thread_rebuilds_even_when_idle():
    wd, state, calls, clock = make()
    state["alive"] = False
    _tick(wd, clock, 1)
    assert calls["rebuild"] == 1


def test_dead_listener_thread_rebuilds_with_keys_down():
    wd, state, calls, clock = make()
    state["alive"] = False
    state["down"] = True
    _tick(wd, clock, 1)
    assert calls["rebuild"] == 1


# --- stuck-combo self-heal -------------------------------------------------
def _counting_reconcile():
    healed = {"n": 0}

    def reconcile():
        healed["n"] += 1
        return True

    return reconcile, healed


def test_stuck_combo_is_healed_after_the_sustain():
    # tracker active + keys physically UP (a lost key-up), sustained heal_ticks.
    reconcile, healed = _counting_reconcile()
    wd, state, calls, clock = make(reconcile=reconcile)
    state["active"] = True
    state["down"] = False
    _tick(wd, clock, 1)
    assert healed["n"] == 0            # 1st up-reading (heal_ticks == 2)
    _tick(wd, clock, 1)
    assert healed["n"] == 1            # 2nd -> heal
    assert calls["rebuild"] == 0       # healing is not a rebuild


def test_a_queued_release_is_not_stolen_by_the_heal():
    # active + up for a single tick — a release still queued behind a slow
    # handler — must NOT heal; it clears next tick as the worker catches up.
    reconcile, healed = _counting_reconcile()
    wd, state, calls, clock = make(reconcile=reconcile)
    state["active"] = True
    state["down"] = False
    _tick(wd, clock, 1)               # 1st up-reading
    assert healed["n"] == 0
    state["active"] = False           # worker processed the queued release
    _tick(wd, clock, 1)               # sustain broken
    assert healed["n"] == 0


def test_heal_does_not_fire_while_keys_are_down():
    reconcile, healed = _counting_reconcile()
    wd, state, calls, clock = make(reconcile=reconcile)
    state["active"] = True
    state["down"] = True              # genuinely held
    _tick(wd, clock, 5)
    assert healed["n"] == 0


# --- robustness ------------------------------------------------------------
def test_tick_survives_a_failing_provider():
    def boom():
        raise RuntimeError("nope")

    wd = HotkeyWatchdog(is_alive=boom, combo_down=boom, combo_active=boom,
                        rebuild=boom, reconcile=boom, clock=Clock())
    wd.tick()                          # must not raise


def test_start_and_stop_are_safe():
    wd, state, calls, clock = make()
    wd.start()
    wd.stop()                          # daemon thread exits on the stop event


# --- a key whose release we never see (Win+L: it comes up on the lock screen) ---
CTRL, WIN = keyboard.Key.ctrl, keyboard.Key.cmd
CODES = {key: _pollable_vks(_key_tokens(key)) for key in (CTRL, WIN)}   # of this system
BOTH_WAYS = pytest.mark.parametrize("first,second", [
    (WIN, CTRL), (CTRL, WIN)])


class Keys:
    """A keyboard: the hotkey's hook on one side, what the OS knows on the other."""

    def __init__(self, monkeypatch, start=None, stop=None, dispatcher=None):
        monkeypatch.setattr(keyboard, "Listener", SpyListener)
        monkeypatch.setattr(HotkeyWatchdog, "start", lambda self: None)
        self.held, self.calls, self.clock = set(), [], Clock()
        self.mgr = HotkeyManager(
            "ctrl+win", start or (lambda: self.calls.append("start")),
            stop or (lambda: self.calls.append("stop")),
            on_cancel=lambda: self.calls.append("cancel"),
            dispatcher=dispatcher, clock=self.clock, scheduler=FakeScheduler(),
            key_state=lambda code: code in self.held)
        self.mgr.start()

    def down(self, key):
        self.held |= CODES[key]
        self.mgr._listener.on_press(key)

    def up(self, key, seen=True):
        self.held -= CODES[key]
        if seen:
            self.mgr._listener.on_release(key)

    def wait(self, ticks=1):
        _tick(self.mgr._watchdog, self.clock, ticks)


@pytest.fixture
def keys(monkeypatch):
    assert all(CODES.values())
    k = Keys(monkeypatch, dispatcher=_InlineDispatcher())
    yield k
    k.mgr.stop()


@BOTH_WAYS
def test_a_key_released_on_the_lock_screen_does_not_arm_the_hotkey(keys, first, second):
    keys.down(first)
    keys.up(first, seen=False)
    keys.wait(2)
    for _ in range(2):                  # Ctrl+A, Ctrl+C: used to latch hands-free
        keys.down(second)
        keys.clock.advance(0.05)
        keys.up(second)
        keys.clock.advance(0.1)
    assert not keys.calls and keys.mgr.gesture.state == "IDLE"
    keys.down(first)                    # and the hotkey itself still works
    keys.down(second)
    keys.wait(4)
    keys.up(second)
    assert keys.calls == ["start", "stop"]


@BOTH_WAYS
def test_a_key_that_is_really_held_is_never_dropped(keys, first, second):
    keys.down(first)
    keys.wait(40)
    keys.down(second)
    assert keys.calls == ["start"]


@BOTH_WAYS
def test_a_press_the_os_does_not_know_yet_is_kept(keys, first, second):
    # The hook hears of a press a moment before the OS counts the key as down,
    # and the poll can fall right in between. Also straight after a lost release.
    for lost_before in (False, True):
        if lost_before:
            keys.down(first)
            keys.up(first, seen=False)
            keys.wait(1)
        keys.mgr._listener.on_press(first)
        keys.wait(1)
        keys.held |= CODES[first]
        keys.wait(3)
        keys.down(second)
        assert keys.calls == ["start"]
        keys.wait(4)
        keys.up(second)
        keys.up(first)
        assert keys.calls == ["start", "stop"]
        keys.calls.clear()


def test_a_held_hotkey_is_left_to_the_other_repair(keys):
    keys.down(CTRL)
    keys.down(WIN)
    keys.wait(5)
    assert keys.calls == ["start"]
    keys.up(WIN, seen=False)
    keys.wait(2)
    assert keys.calls == ["start", "stop"]
    keys.up(CTRL)
    keys.wait(5)
    assert keys.calls == ["start", "stop"] and not keys.mgr._combo._pressed


def test_a_shortcut_right_after_the_lost_release_is_only_a_tap(keys):
    # Nobody is back from the lock screen this fast. Still: what one poll has
    # seen counts on, and the second shortcut does not latch a recording.
    keys.down(WIN)
    keys.up(WIN, seen=False)
    keys.wait()                         # 0.15 s: reads up for the first time
    keys.clock.advance(0.10)
    keys.down(CTRL)                     # Ctrl+A
    keys.clock.advance(0.05)
    keys.mgr._watchdog.tick()
    keys.clock.advance(0.03)
    keys.up(CTRL)
    keys.clock.advance(0.12)
    keys.mgr._watchdog.tick()           # reads up again
    keys.clock.advance(0.04)
    keys.down(CTRL)                     # Ctrl+C
    keys.up(CTRL)
    assert keys.mgr.gesture.state == "TAP_WAIT"
    keys.mgr.gesture._tap_wait_expired()
    assert keys.calls == ["start", "cancel"]        # thrown away, never written


@pytest.mark.parametrize("busy_with", ["opening", "closing"])
def test_a_double_tap_survives_a_slow_microphone(monkeypatch, busy_with):
    # The worker is busy, so the taps wait in line. Compared with the keyboard,
    # they looked like lost releases, and the hands-free recording never came.
    entered, go_on, done = threading.Event(), threading.Event(), threading.Event()

    def slow():
        entered.set()
        assert go_on.wait(5)
    keys = Keys(monkeypatch, **{"start" if busy_with == "opening" else "stop": slow})
    try:
        keys.down(CTRL)
        keys.down(WIN)
        if busy_with == "closing":      # a hold ends, and Ctrl stays down
            keys.mgr._dispatcher.submit(lambda: keys.clock.advance(0.6))
            keys.mgr._dispatcher.submit(done.set)
            assert done.wait(5)
            done.clear()
        keys.up(WIN)
        taps = 1 if busy_with == "opening" else 2
        assert entered.wait(5)
        keys.wait()
        for _ in range(taps):
            keys.down(WIN)
            keys.up(WIN)
        keys.up(CTRL)
        keys.wait(4)
        go_on.set()
        keys.mgr._dispatcher.submit(done.set)
        assert done.wait(5)
        assert keys.mgr.gesture.state == "HANDS_FREE"
    finally:
        go_on.set()
        keys.mgr.stop()


@pytest.mark.parametrize("hotkey,char,code", [("ctrl+/", "/", 0xBF), ("ctrl+1", "1", 0x61)])
def test_the_key_that_was_really_pressed_is_the_one_to_poll(hotkey, char, code):
    # "/" has no code we know beforehand, and this "1" is the number pad's.
    calls, held = [], {code}
    combo = _Combo(parse_hotkey(hotkey), lambda now: calls.append("down"),
                   lambda now: calls.append("up"))
    combo.press(keyboard.KeyCode.from_char(char), keyboard.KeyCode.from_vk(code))
    for _ in range(5):
        combo.forget_released(held.__contains__)
    combo.press(CTRL)
    held |= CODES[CTRL]
    for _ in range(5):
        combo.reconcile(held.__contains__)
    assert calls == ["down"]
    held.clear()
    combo.reconcile(held.__contains__)
    assert calls == ["down", "up"]


def test_a_key_without_any_code_is_left_alone():
    calls = []
    combo = _Combo(parse_hotkey("ctrl+/"), calls.append, calls.append)
    combo.press(keyboard.KeyCode.from_char("/"))
    for _ in range(5):
        combo.forget_released(lambda code: False)
    combo.press(CTRL)
    assert len(calls) == 1
