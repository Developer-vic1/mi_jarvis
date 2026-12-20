# Flujo de desarrollo

- **main** contiene versiones estables. La publicación integra una versión validada desde develop.
- **develop** integra las funcionalidades que han pasado sus criterios de aceptación.
- **feature/** contiene una fase o cambio acotado. Crea cada rama desde develop e intégrala mediante un merge explícito.
- **release/** prepara una versión cuando haya que estabilizarla antes de publicar. Integra la versión publicada en main y devuelve las correcciones a develop.
- **hotfix/** parte de main para correcciones urgentes de una versión publicada. Integra la corrección en main y en develop.

## Ciclo de una fase

1. Revisa las ramas, el estado de trabajo y los módulos implicados.
2. Documenta el alcance, los componentes reutilizados y los criterios de aceptación.
3. Implementa y prueba desde las entradas normales. Ejecuta pruebas de escritorio y hardware en cada sistema correspondiente.
4. Registra resultados y verificaciones pendientes.
5. Integra la rama en develop cuando pasen sus pruebas de aceptación.

Mantén la documentación compartida en esta carpeta. Guarda los ajustes privados de asistentes, editores y sesiones en el entorno local. Excluye datos personales, muestras de audio y modelos descargados.

## Skills de trabajo

- Usa Caveman e i-have-adhd para comunicar el estado, priorizar el siguiente paso y reducir texto repetido. Conserva el detalle técnico en código, pruebas e informes.
- En tareas de interfaz, usa UI UX Pro Max cuando esté disponible y añade skills de diseño, accesibilidad o motion design según su aporte. Aplica las referencias aprobadas y comprueba el resultado dentro del producto.
- Mantén la instalación y configuración de skills en el entorno local. Registra aquí solo las reglas compartidas.
