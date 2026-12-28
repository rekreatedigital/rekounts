# Install the free Mac preview

Download from the [0.5.3 Mac preview release](https://github.com/rekreatedigital/rekounts/releases/tag/v0.5.3-mac-preview.1).
This preview is for testing on a real Mac before a supported Mac release.
It is not Developer ID signed or notarized by Apple. You do not need an Apple
Developer membership or payment to try it.

## Choose your download

Open Apple menu → **About This Mac**:

| What it says | Download |
| --- | --- |
| Chip: Apple M1 or newer | `Rekounts-macos-arm64-preview.dmg` |
| Processor: Intel | `Rekounts-macos-x86_64-preview.dmg` |

Both require macOS 13 or newer. Automated checks, among them complete dictations
into TextEdit, ran on macOS 15 and 26 with both processors. Nobody has tried it by
hand yet, and macOS 13 and 14 have not been tested. This is a Mac desktop app; it
is not an iPhone or iPad app.

## Install and open

1. Open the downloaded `.dmg` file. Drag **Rekounts** onto **Applications**.
2. Eject the disk image, then open Rekounts from Applications. macOS checks it
   first ("Verifying Rekounts"). Let that finish; it can take a minute or two.
3. macOS then says it could not verify Rekounts. Choose **Done**, not Move to
   Trash. If you trust the download, allow it once:
   - Open **System Settings → Privacy & Security**, scroll down to **Security**
     and choose **Open Anyway** next to Rekounts.
   - macOS asks once more. This time choose **Open Anyway**, not Done. (Apple's
     instructions call this button **Open**.)
   - Enter your Mac password.

   ![The four windows in this order: Done, Open Anyway in System Settings, Open Anyway once more, your Mac password](img/mac-open-anyway.png)

   The pictures are from macOS 26. See also [Apple's instructions](https://support.apple.com/en-us/102445).
   Managed Macs may not permit this exception. Do not disable macOS security
   globally or run Terminal commands to remove its checks.
4. Wait for the first speech-model download (about 486 MB). The interface can
   take several minutes to appear. Later launches reuse that model.
5. Rekounts' Permissions window opens. Allow all three:
   - **Input Monitoring**, for the hotkey: macOS asks about keystrokes by itself.
     Choose **Open System Settings**, switch Rekounts on and enter your Mac
     password. If macOS offers to quit and reopen Rekounts, choose **Later**.
   - **Microphone**, to hear you: choose **Allow…**, then **Allow**.
   - **Accessibility**, to insert your words: choose **Allow…**, then **Open
     System Settings**, and switch Rekounts on. If macOS asks about keystrokes
     instead, allow that first, then choose **Allow…** once more.

   You can reopen Permissions from the menu-bar icon.
6. Quit and reopen Rekounts. Until then Input Monitoring goes on saying **Needs
   access**, even when you have switched it on. If the hotkey does nothing after
   that, choose **Open Settings** next to Input Monitoring and switch Rekounts on
   there.

## A short first test

1. Open TextEdit and click in a new document. Hold **Control + Command**, speak
   a short sentence, and release. Confirm the words appear in TextEdit.
2. Try a browser text box. The small recording pill should not take focus
   away from the text field.
3. Copy some text, dictate another sentence, then paste manually. Confirm your
   original clipboard text is still there.
4. Open Scratchpad from the Rekounts menu. Dictate into it, close it, and reopen
   it. Confirm the note is preserved.
5. Quit, turn Wi-Fi off, reopen, and dictate again using the downloaded model.

Reply with your Mac chip, macOS version and which steps passed or failed.
For example: `M2 / macOS 15.7 / TextEdit passed / browser paste failed`.
Avoid including private dictation. A fuller checklist is in
[MACOS-TESTING.md](../MACOS-TESTING.md).

The current app reports version **0.5.3**, published as `v0.5.3-mac-preview.1`.
It is built from the same code as the Windows release of that version and has the
optional Nano model for English (Settings → Speech model), which is also the
faster one on a Mac ([measured](accuracy.md)). Tell us how it does with your
voice. See [what's new](../CHANGELOG.md).

## Updating

macOS ties the three permissions to the exact build. After an update they still
**look** switched on, but they no longer work, and switching them off and on does
not help. So the old entries have to go first:

1. Quit Rekounts from its menu-bar icon.
2. Open the new `.dmg`, drag **Rekounts** onto **Applications** and choose
   **Replace**. Settings, history, notes and speech models stay; they are not
   inside the app.
3. In **System Settings → Privacy & Security**, open **Accessibility**, select
   Rekounts and remove it with **−**. Do the same under **Input Monitoring**.
   macOS asks for your Mac password.
4. Open Rekounts from Applications. macOS blocks the new version like the first
   time. Choose **Done**, then **Open Anyway**, as in step 3 above.
5. Its Permissions window opens by itself. Allow everything again, as in steps 5
   and 6 above.

These steps were tried on macOS 15 and 26, on Apple Silicon and on Intel.

A microphone you connect while Rekounts is running is used after you quit and
reopen it.

This preview is separate from the stable Windows download. **Check for Updates**
opens a release page; it does not install an update itself, and the stable update
check does not offer prereleases. Use the [Mac download page](https://rekounts.com/mac.html)
to get this preview.
