"""Menu and Moonraker capabilities. Standard printers need no AFC mapping."""
import os

PROFILE = os.environ.get("KOBRALINK_PRINTER", "standard")
if PROFILE not in ("standard", "afc4"):
    raise ValueError("Expected standard or afc4")

AFC = PROFILE == "afc4"
LANES = tuple(f"lane{i}" for i in range(1, 5)) if AFC else ()
HOME = ("Print", "Temperature", "Move", "AFC" if AFC else "Extrude", "Macros", "More")
MORE = (("Extrude",) if AFC else ()) + ("Settings", "Fan", "Lights", "Bed level", "Bed mesh", "System", "All panels")
ADJUST = ("Z offset",) + (("AFC",) if AFC else ()) + ("Temperature", "Fine tune", "Fan", "Lights", "All controls")

QUERY = ("/printer/objects/query?webhooks=state&print_stats=state,filename,info,total_duration,print_duration,filament_used"
         "&idle_timeout=state&pause_resume=is_paused&toolhead=homed_axes"
         "&manual_probe=is_active&gcode_move=homing_origin&save_variables=variables"
         "&gcode_macro%20_km_save_state=is_ephemeral"
         "&extruder=temperature,target&heater_bed=temperature,target")
if AFC:
    QUERY += "&AFC" + "".join("&AFC_lane%20" + name for name in LANES)
