# Enrutamiento determinista

El cerebro procesa entradas en `nucleo/cerebro.py`. El gestor conversacional conserva los turnos pendientes y consume las confirmaciones al resolverlas. Las negaciones cancelan el turno pendiente y bloquean el despacho de herramientas.

El enrutador usa la identidad, el estado del sistema, las matemáticas de SymPy, los hechos locales y el NLP existente. El NLP produce puntuaciones de 0 a 100. El enrutador usa una escala de 0 a 1. Las consultas explicativas sin cobertura reciben una respuesta local de alcance limitado.

Godot recibe estados y actividad mediante el EventBus y el servidor IPC local. Voz y texto comparten el cerebro. Los controles directos de Godot usan el catálogo estático de capacidades.
