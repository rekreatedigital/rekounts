"""The published update steps, in exactly that order, with the released files. Throwaway check."""
from mac import *
from update import *


def step_1_old_preview_works():
    install(OLD, "old"); Path("/tmp/e2e-stale").write_text(requirement()[1]); launch(); shot("1-first-start"); question("1-first-start"); by_hand("1")
    quit_by_button(); launch(); all_allowed("1. old preview: allowed by hand, everything counts"); dictate("1-old-preview", **SHORT); quit_app()


def step_2_replace(): sh(["shasum", "-a", "256", str(NEW)]); install(NEW, "new"); grants("after replacing:")


def step_3_minus():
    sh("killall 'System Settings'", show=False); time.sleep(1); say("Rekounts is running:", bool(pid_of("Rekounts")))
    for which in ("Accessibility", "Input Monitoring"): minus(which, "3")


def step_4_open_and_allow(): launch(); shot("4-opened"); question("4-opened"); by_hand("4")


def step_5_reopen_and_dictate():
    quit_by_button(); launch(); all_allowed("5. new version: everything counts"); question("5-reopened"); dictate("5-after-the-update"); history()


for s in (machine, microphone, prepare, step_1_old_preview_works, step_2_replace, step_3_minus, step_4_open_and_allow, step_5_reopen_and_dictate): step(s)
finish()
