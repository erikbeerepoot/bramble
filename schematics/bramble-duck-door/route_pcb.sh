#!/bin/sh
# Full PCB pipeline: schematic netlist -> placement -> Freerouting -> cleanup -> DRC.
# Usage: ./route_pcb.sh /path/to/freerouting-1.5.0.jar [work_dir]
set -e
JAR="$1"
WORK="${2:-$(mktemp -d)}"
HERE="$(cd "$(dirname "$0")" && pwd)"
KICAD_PY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
KICAD_CLI=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
cd "$HERE"
"$KICAD_CLI" sch export netlist --format kicadsexpr bramble_duck_door.kicad_sch -o "$WORK/netlist.net" >/dev/null 2>&1
python3 verify_netlist.py "$WORK/netlist.net"
"$KICAD_PY" gen_duck_door_pcb.py "$WORK/netlist.net" 2>/dev/null
"$KICAD_PY" -c "import pcbnew; pcbnew.ExportSpecctraDSN(pcbnew.LoadBoard('bramble_duck_door.kicad_pcb'), '$WORK/board.dsn')" 2>/dev/null
python3 dsn_classes.py "$WORK/board.dsn"
(cd "$WORK" && java -jar "$JAR" -de board.dsn -do board.ses -mp 40 > freerouting.log 2>&1)
"$KICAD_PY" -c "import pcbnew; b = pcbnew.LoadBoard('bramble_duck_door.kicad_pcb'); pcbnew.ImportSpecctraSES(b, '$WORK/board.ses'); b.Save('bramble_duck_door.kicad_pcb')" 2>/dev/null
"$KICAD_PY" post_route.py 2>/dev/null | grep -v Debug
python3 netclasses.py >/dev/null  # pcbnew saves reset the project's net classes
"$KICAD_CLI" pcb drc --schematic-parity --severity-all -o "$WORK/drc.rpt" bramble_duck_door.kicad_pcb 2>/dev/null | grep -E "Found"
grep -E "^\[" "$WORK/drc.rpt" | sed 's/\].*/]/' | sort | uniq -c || true
