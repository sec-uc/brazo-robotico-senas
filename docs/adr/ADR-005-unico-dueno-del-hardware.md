# ADR-005: Control de actuadores como único dueño del modelo del hardware

Estado: Aceptado · Fecha: 2026-09-12

## Contexto
Los límites de los 15 servos, el orden de ejecución y el protocolo serial estaban copiados en tres archivos de la app (P4), con riesgo de daño físico si divergen. El protocolo actual no tiene ACK.

## Decisión
`services/actuator-control/app/hardware.py` es la única definición de servos, límites, posiciones iniciales, orden de ejecución y trama serial. Todo ángulo recibido se recorta aquí. Los drivers (`simulator`, `serial`) implementan una interfaz común; una instancia por robot (sin queue group) y ejecución en serie con cola interna.

## Alternativas consideradas
- **Validar en Traducción a señas**: obligaría a ese servicio a conocer el hardware; rompería la sustitución del brazo.
- **ROS 2 desde el inicio**: deseable a futuro; se modela como un driver más.

## Revisión (2026-11-19): trayectoria en el servicio de actuadores
Hasta v1.1.x, con el brazo real conectado a la tableta, el cliente móvil generaba la trayectoria de mínimo jerk y conocía la temporización del firmware: una desviación de esta ADR. La trayectoria pasa a `services/actuator-control/app/trajectory.py` (mismos parámetros calibrados en el brazo) y al driver `trajectory`, que escribe la trama heredada en cualquier puerto de pyserial: local (`/dev/tty…`), la tableta como **puente USB** que solo reenvía bytes (`SERIAL_PORT=socket://<tableta>:7000`) o `loop://` en pruebas. La tableta ya no recibe ángulos, límites ni orden: solo bytes.

Además, el contrato deja de fijar 15 articulaciones (`ServoTarget.servo_id` sin máximo): cada robot publica su modelo de articulaciones en `GET /actuator/servos`, el actuador descarta las que no tiene y rechaza con 422 las órdenes manuales a articulaciones inexistentes, y el vocabulario declara la longitud de sus poses (`JOINT_COUNT`). Cada evento lleva `origin_id` (el ingreso que originó la cadena) y el actuador descarta planes repetidos del mismo origen (entrega al menos una vez).

## Consecuencias
+ Cambiar de brazo = un driver + una tabla.
+ La tableta pasa a ser intercambiable por cualquier puente serie-red; ya no hay lógica de hardware en clientes.
− El puente por red añade la variabilidad de la Wi-Fi a la cadencia de comandos (el firmware tolera ráfagas cortas; volver a medir QA-02 en el brazo con el driver `trajectory`).
− `done` con driver serial significa "comandos enviados": añadir ACK requiere modificar el firmware (trabajo futuro, registrado en riesgos).
