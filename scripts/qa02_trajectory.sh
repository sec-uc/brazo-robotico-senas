#!/bin/bash
# QA-02 con el driver trajectory (ADR-005): el actuador genera la trayectoria y la tableta solo reenvía bytes.
# Mismas 60 sesiones de texto que qa02_tablet.sh; el texto entra por la pasarela (e2e_demo.py) en vez de la
# pantalla de la tableta: el envío medido (actuador → puente → brazo) es el mismo y la corrida no depende de ADB.
#   LOG=<log del actuador nativo> scripts/qa02_trajectory.sh
LOG=${LOG:?log del actuador}; S=$(dirname "$0"); OUT=$S/../results/qa02_trajectory_log.txt; SES=$S/../results/qa02_trajectory_sesiones.txt
PY=${PY:-$S/../.venv/bin/python}
WORDS="abajo agua arriba bien cuatro hola mal mama manana mano manzana mas%so%smenos mejor mesero miel mil moneda ocho un%sratito uno"
: > $SES; tail -n0 -F "$LOG" | grep --line-buffered RSP_ARM > $OUT &
LP=$!
k=0
for rep in 1 2 3; do for w in $WORDS; do
  k=$((k+1)); t=${w//%s/ }; echo "$k $w $($PY -c 'import time;print(int(time.time()*1000))')" >> $SES
  $PY $S/e2e_demo.py "$t" > /dev/null 2>&1 || echo "sesión $k ($t) falló"
  sleep 4; last=$(grep -c . $OUT)
  while sleep 4; do n=$(grep -c . $OUT); [ "$n" = "$last" ] && break; last=$n; done
done; done
kill $LP; echo "sesiones=$k gestos=$(grep -c . $OUT)"
