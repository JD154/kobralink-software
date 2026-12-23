# Using KobraLink

Turn to highlight, press to select, use the back arrow for one level, or hold for 0.75 seconds and release to return home. During printing the long press returns to job status. The status icon opens connection stats, SPI speed and idle brightness.

| Move and Z offset | Macro favorites |
|:---:|:---:|
| ![Motion menu](images/move.png) | ![Pinned macros](images/favorites.png) |

In **Macros → Edit favorites**, select a category and press to toggle a star. Your selected macros appear at the top, in the order you added them. Opening one shows its review screen. Changing favorites never runs a macro.

## AFC

When AFC is idle, open **AFC → Lane → Material**, select the filament type, review the previous and new values, then turn to **Save** and press. The underline marks the current material. KobraLink sends `SET_MATERIAL` for the physical lane and checks the reported value. AFC may adjust filament density and use the new material to choose temperatures for later operations. The picker lists material names only. Check your hardware and AFC configuration for filament compatibility. Color remains a separate setting. Lane edits are disabled during printing and pause.

With `afc4`, the print review compares the lane material with the filament type reported by the slicer.

With an empty tool, choose **Load** on a lane with filament. With filament in the tool, choose **Unload** on the active lane or **Change** on the destination lane. If any axis needs homing, each action offers **Home All** with **Cancel** selected initially. Confirming **Home All** sends only `G28`. Once Klipper reports all three axes homed and AFC is ready, press the original action again and confirm the filament movement. **Eject** and AFC's `auto_home` setting are unchanged. On HTLF, **Filament detected** represents the lane switch and **At hub** reflects AFC's saved lane status.

## Print

| No filament changes planned | AFC filament changes planned |
|:---:|:---:|
| ![Layer 38 of 76 with 31 minutes and 50 seconds elapsed](images/job-elapsed.png) | ![Layer 38 of 76 with 3 of 13 AFC changes completed](images/job-afc.png) |

During printing and pauses, **Elapsed** beside **Layer** shows how long the job has been running. The estimate above the progress bar shows the time left. Long filenames scroll horizontally and pause at each end. Short names stay still.

On the AFC profile, jobs with planned filament changes show **AFC changes** from the first layer, even before the first change. The display uses the live AFC count and falls back to the file's planned count when available. An AFC error takes priority over both metrics.

**Layer** uses Klipper's live counter when available. If the slicer omitted the counter, KobraLink can track the file position against `;LAYER_CHANGE`, `;CHANGE_LAYER` or `;LAYER:n` comments in a locally readable G-code file. The display shows a dash for an unknown layer, including when the marker count disagrees with the reported total.

After a print finishes or is cancelled, the summary shows the model, elapsed time, filament used and current bed temperature. **Home** is selected by default. Clear the bed before repeating a job. **Reprint** checks the file and opens the usual review, including AFC lane assignments when enabled. Starting the job still requires confirmation.

**Print → Recent prints** lists up to 20 distinct files from the last 100 Moonraker jobs, sorted by the most recent successful completion. Upload dates do not affect the order. The list skips deleted files and files whose metadata has changed. If history is empty or unavailable, select **All files**.

**Print → All files** checks the active folder when opened and every five seconds while browsing. Moonraker events can update the list sooner. The list keeps your sort order. The first row follows that order, and a selection farther down follows the same file when other files are added.

## Z offset

![Proposed adjustment alongside the current Z offset](images/z-offset.png)

Open **Move → Z offset**. If any axis needs homing, press **Home All**, clear the bed and travel path, then turn right and confirm. The editor waits for Klipper to acknowledge homing and report all three axes homed. It returns to the adjustment steps without applying a step. During printing use **Adjust → Z offset**. Negative steps move the nozzle closer to the bed. Steps of 0.025 and 0.050 mm require a second press.

**Save** reviews a permanent calibration change. With an active klipper-macros sheet, normal adjustments already persist on the sheet outside temporary macro states. Choose **Keep** to retain that behavior. **Save & restart** stages the current offset with Klipper's [probe](https://www.klipper3d.org/G-Codes.html#z_offset_apply_probe) or [endstop](https://www.klipper3d.org/G-Codes.html#z_offset_apply_endstop) command and verifies the pending value before [saving and restarting Klipper](https://www.klipper3d.org/G-Codes.html#save_config). This requires an idle printer, nozzle and bed targets at zero and no other pending configuration changes.

For a recognized single-sheet klipper-macros setup, the preview shows the new probe calibration, the sheet offset returning to zero and the updated sheet reference. Multiple sheets and unknown overrides require manual review. The variables file and printer configuration are separate writes. If interrupted, check the probe calibration, saved sheet offset and pending config in Mainsail before printing again.

## Temperature

![Nozzle target editor](images/temperature.png)

Open **Temperature**, or **Adjust → Temperature** during a print. **Current** shows the measured temperature. Choose **Nozzle** or **Bed** and press to edit its **Target** in place.

- Turn the knob to change **New target**. Slow turns adjust by 1 °C per detent. Sustained fast turns accelerate to 5 °C for the bed and up to 10 °C for the nozzle. Pause briefly or reverse for fine adjustment.
- Press once to apply the displayed value and return to the heater rows. Turning alone sends no command. To turn off the selected heater, turn down to **Off** and press.
- Hold to discard the edit and return to Home or the print screen. Pressing at the original target exits without sending a command. An external target change, a change in print state or 60 seconds of inactivity cancels the draft.
- **Presets**, **Steps** and **Cooldown** use the heater selection under **More**. Individual target edits affect only the chosen heater. **More** also provides the advanced keypads and available calibration controls.

## Fan speed

![Part fan speed editor](images/fan.png)

Open **More → Fan**, or **Adjust → Fan** during a print. Press **Part Fan** or a manual auxiliary fan. **Current** shows the speed reported by KlipperScreen as a percentage. Turn to preview **New speed** from 0 to 100%. Slow turns change one percentage point per detent. Sustained fast turns change five. Pause briefly or reverse to return to fine adjustment.

Press once to apply. Hold to discard the change and return home. When there is one adjustable fan, **Off** and **Max** open the same editor at 0% and 100%. Fans marked **Auto** are read-only. A change in reported speed or print state cancels an edit. A later command from the print file can change the speed again.

## Bed screws

Open **More → Bed level**. With `[screws_tilt_adjust]`, choose **Measure screws** or **Measure again**. Review any Home All or Z tilt step, clear the bed, then select **Measure**. The last reading stays available between visits. After turning a physical screw, measure again to update the values.

On a four-corner bed, the rear screws appear at the top. Turn the knob to select a corner, then press to see its clock dial, direction, total angle and measured Z. Turn to compare screws and press to return. Leave the reference screw alone. Amber highlights adjustments of at least six clock minutes. One full turn equals 60 minutes. See [Klipper's leveling guide](https://www.klipper3d.org/Manual_Level.html).

Browsing readings never moves the nozzle. **Tools** contains manual moves, motor release and shortcuts. Other layouts use named rows. Printers with only `[bed_screws]` keep manual positioning.

## Bed mesh

Open **More → Bed mesh** on printers configured with `[bed_mesh]`. The map uses the probe grid and shows its X/Y limits in millimeters. The grid fills the available display area, so its proportions may differ from the measured region. An [adaptive mesh](https://www.klipper3d.org/Bed_Mesh.html#adaptive-meshes) can cover just part of the bed.

![Example of a seven by seven grid](images/mesh.png)

- Blue marks lower points and amber marks higher ones relative to this mesh. **Range** is the difference between the highest and lowest points. Compare numeric values across profiles because each grid has its own color scale.
- Press **Inspect** and turn the knob to read each point's X, Y and Z. Press again to return. Small grids show rounded values in the cells. Dense grids use color only until you select a point.
- Under **Profiles**, **Preview** lets you inspect a saved mesh without activating it. **Load profile** switches to it. **Clear active mesh** keeps saved profiles. For **Save as…**, choose a unique name using up to 32 letters, digits, dots, underscores or hyphens.
- **Calibrate** starts a new measurement after confirmation. Review the listed homing and leveling steps and clear the bed before confirming.

## WLED lights

The optional panel reads the local Moonraker configuration when opened. It uses `[wled leds]` or a single named WLED strip configured for HTTP with a private IPv4 address. The Linux host needs access to the controller's [WLED JSON API](https://kno.wled.ge/interfaces/json-api/) and `/presets.json` for the preset list. The panel talks directly to WLED, so Moonraker's cached values may differ. No new printer macro is needed.

- Open **More → Lights**, or **Adjust → Lights** during a print. **Power** toggles the controller. **Presets** recalls a saved scene. After a preset named Off, powering on recalls Default if available.
- **Brightness** controls the master level. Select a zone to adjust its power, relative brightness or solid color. A zone at 100% uses the full master level. Turning the knob changes brightness live. Press to keep the level and exit. To restore the exact starting brightness, turn one more detent past either end of the scale and press the back arrow. This restores brightness only. WLED may show the preset as Custom after a manual adjustment.
- The brightness panel sends the latest level while turning and skips intermediate values when the device is busy. It uses a zero transition for that update only. If another controller changes the scene, reopen the panel to edit the new state.
- A solid color replaces the selected zone's effect. Changes affect the current state only. Existing presets and printer automations can subsequently change colors, brightness or the set of zones. The panel refreshes while open and checks for external changes before writing.
