# Hero64 FM Keytar

Play a software synth from a six-fret Guitar Hero Live wireless guitar and the PS3/Wii U USB receiver (`12ba:074b`). Hero64 reads the receiver and sends standard MIDI. Load an FM synth or any other instrument in your DAW to make sound.

## Start on macOS

From this project directory, with Python 3.12 installed:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/hero64
```

With [uv](https://docs.astral.sh/uv/), the equivalent is `uv run --python 3.12 hero64`.

Plug in the receiver and power on and pair the guitar. In your DAW, enable **Hero64 FM Keytar** as a MIDI input, create a software instrument track, and arm it or enable input monitoring. If your DAW only lists ports at startup, start Hero64 first. The default MIDI channel is 1. Press Ctrl+C to stop the bridge.

## Control panel and auto chord

Install the PyQt6 extra and launch the control panel from this project directory:

```sh
.venv/bin/python -m pip install '.[gui]'
.venv/bin/hero64-gui
```

With uv, use `uv run --python 3.12 --extra gui hero64-gui`. On Windows use the equivalents in `.venv\Scripts`. Stop any CLI instance before clicking **Start MIDI** in the control panel so that the panel can open the same receiver and MIDI source. In FL Studio, look under **Options → MIDI settings → Input**, refresh the device list if needed, and enable **Hero64 FM Keytar** as a generic controller.

- Set **Trigger** to **Tap** for direct fret playing or **Strum** to trigger notes with the strum bar. **Fret notes** set the six individual MIDI note numbers.
- Turn on **Hold notes** to keep the last notes sounding after you lift your fingers. The next tap or strum replaces them. Press **Pause** on the guitar, click **Release notes**, or turn the toggle off to end the hold. In Strum mode, you can also strum with no frets to release the chord when no open note is configured. The CLI equivalent is `--hold-notes`.
- Turn on **Auto chord** to play one chord per exact fret combination. In Strum, hold the desired grip and strum. Releasing any fret from that grip ends the chord. In Tap, the grip changes the chord automatically after the **Tap chord delay** (45 ms by default). Release all frets to stop it immediately.
- Pick a **Preset** in the chord map. **C Major** is the original map. **A Minor** includes an E7 turnaround. **E Blues** puts E7, A7 and B7 on the first three frets. **Jazz Sevenths** starts with a Dm7–G7–Cmaj7 progression. **Power Chords** uses roots, fifths and octaves.
- Built-in presets are read-only. Select any preset and choose **New preset…** to make an editable copy. If you edited the built-in maps in an earlier version, Hero64 puts those edits in separate presets marked **(custom)**.
- Each preset covers all 63 nonempty grips. In a user preset, select a row or hold a grip and click **Use held frets**. Enter note names like `C4 E4 G4` or MIDI numbers like `60 64 67`, then click **Save chord**. Blank notes mute the combination. **Reset chord** restores that row to the starting chord from when you created or imported the preset.
- To use a guitar fingering instead, click **Guitar shapes…**, pick a root and chord type, then select a voicing to see its diagram. **Use voicing** previews the shape in the table and fills the notes field. **Save chord** keeps that fingering with the preset through export and import. For rows without a chosen shape, the **Guitar shape** column shows an exact match when available, or a suggested shape with the same chord tones in different octaves. Suggestions leave your saved MIDI notes alone. The picker includes 3,283 six-string shapes in standard tuning and works offline.
- Use **Export…** to save a user preset as a Hero64 JSON file and **Import…** to load it. Imports always create a new preset. If a name is taken, Hero64 adds a number to the imported name.
- The panel saves user presets locally and applies edits while the bridge is running. To use a built-in preset from the CLI, run `hero64 --auto-chord --mode tap --chord-preset e-blues`. The CLI uses its own arguments.

## Play

| Control | MIDI behavior |
| --- | --- |
| White 1, Black 1 | C4, D4 (60, 62) |
| White 2, Black 2 | E4, F4 (64, 65) |
| White 3, Black 3 | G4, A4 (67, 69) |
| Strum up or down | Trigger all held frets at velocity 100. Notes sustain until you release their fret or strum again. |
| D-pad up or down | Shift by an octave. The available range depends on the note mapping. |
| Whammy | Bend pitch upward. Set your synth's upward bend range to the desired interval. |
| Hero Power | Hold for modulation wheel (CC 1). Release to return to zero. |

Use `--mode tap` to play frets directly in keytar style. Hold a fret to sustain it. For a different scale or layout, pass six MIDI note numbers in the table's fret order. For an open-string note in strum mode, use `--open-note 48`. It sounds while the strum bar is held.

```sh
.venv/bin/hero64 --mode tap --notes 60 62 63 65 67 70 --channel 2 --velocity 96
```

## Windows and Linux

- **Windows.** In PowerShell, run `py -3.12 -m venv .venv` and `.\.venv\Scripts\python.exe -m pip install .`. Keep the stock Windows HID driver for the receiver. Create a virtual MIDI cable such as [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html), then run `.\.venv\Scripts\hero64.exe --port "Your Cable Name"`. Select the cable as the DAW's MIDI input.
- **Linux.** Use the macOS Python setup commands. RtMidi uses ALSA by default on typical Linux wheels, so make sure the ALSA sequencer is available. If your DAW does not show the virtual source, route it in your MIDI patchbay or pass an existing destination with `--port`. If opening the receiver fails with a permission error, your session needs access to its hidraw device. On a desktop with systemd-logind, put the following rule in `/etc/udev/rules.d/70-hero64.rules`, run `sudo udevadm control --reload-rules`, and reconnect the receiver.

```udev
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="12ba", ATTRS{idProduct}=="074b", TAG+="uaccess"
```

## Diagnostics

- `hero64 --list-devices` lists matching receivers and their serial numbers. Use `--serial SERIAL` if you have several connected.
- `hero64 --monitor` shows the decoded controls without opening a MIDI port. Try holding a fret while strumming. Both should appear in the same line.
- `hero64 --list-ports` lists existing MIDI destinations. Use `--port NAME` or `--port INDEX` to send to one, including an existing macOS IAC bus.
- Use `--whammy-rest` and `--whammy-full` with the raw values shown in monitor mode if your guitar needs calibration.
- If the USB receiver is unplugged, Hero64 releases active notes and waits for it to return. The MIDI port stays open.

After activating the virtual environment, you can invoke `hero64` directly. Use `hero64 --help` for all options.

## Protocol references

The HID keep-alive and report layout are documented by [GHLPokeMachine](https://github.com/Octave13/GHLPokeMachine), the [Linux HID driver](https://github.com/torvalds/linux/blob/v6.12/drivers/hid/hid-sony.c), and [PlasticBand's PS3/Wii U hardware notes](https://github.com/TheNathannator/PlasticBand/blob/main/Docs/Instruments/6-Fret%20Guitar/PS3%20and%20Wii%20U.md).

Guitar voicings are bundled from [David Rubert's chords-db](https://github.com/tombatossals/chords-db/tree/df06fa7b425cf5fd29485ff6591236b3557e3fac) under its [MIT license](hero64/data/chords-db-LICENSE.txt).
