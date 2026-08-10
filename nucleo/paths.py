"""
nucleo/paths.py — Resolución centralizada de rutas de JARVIS.

Regla fundamental: NINGÚN módulo debe hardcodear rutas del sistema operativo.
Toda ruta debe obtenerse a través de JarvisPaths.

Prioridad de resolución:
  1. Variable de entorno JARVIS_DATA_DIR
  2. portable.flag junto al ejecutable  →  ./data/
  3. Linux  →  ~/.local/share/jarvis/
  4. Windows →  %LOCALAPPDATA%\\Jarvis\\
  5. Fallback →  directorio del proyecto / datos/
"""

from __future__ import annotations

import os
import sys
import platform
from pathlib import Path


class JarvisPaths:
    """
    Resolución portable de todas las rutas de JARVIS.

    Uso:
        from nucleo.paths import paths

        # Rutas principales
        paths.data_dir          # directorio raíz de datos
        paths.db_path           # jarvis.db
        paths.logs_dir          # directorio de logs
        paths.models_dir        # modelos ML
        paths.voice_profiles_dir  # perfiles de voz
        paths.backups_dir       # backups

    Modo portable:
        Si existe un archivo 'portable.flag' junto al ejecutable (o en el
        directorio raíz del proyecto), JARVIS usa ./data/ como JARVIS_DATA_DIR.
        Esto permite transportar la instalación completa en una carpeta.
    """

    def __init__(self) -> None:
        self._data_dir: Path | None = None

    # ─────────────────────────────────────────────────────────────────────────
    # DIRECTORIO RAÍZ DE DATOS (resolución única, cacheada)
    # ─────────────────────────────────────────────────────────────────────────

    @property
    def data_dir(self) -> Path:
        """Devuelve y cachea el directorio raíz de datos de JARVIS."""
        if self._data_dir is None:
            self._data_dir = self._resolver_data_dir()
            self._data_dir.mkdir(parents=True, exist_ok=True)
        return self._data_dir

    def _resolver_data_dir(self) -> Path:
        """
        Determina el directorio de datos mediante la cadena de prioridad.
        """
        # 1. Variable de entorno explícita
        env_dir = os.getenv("JARVIS_DATA_DIR")
        if env_dir:
            return Path(env_dir).expanduser().resolve()

        # 2. Modo portable — portable.flag junto al ejecutable o raíz del proyecto
        proyecto_raiz = self._directorio_proyecto()
        if (proyecto_raiz / "portable.flag").exists():
            return proyecto_raiz / "data"

        # Buscar portable.flag junto al ejecutable real
        ejecutable_dir = Path(sys.executable).parent
        if (ejecutable_dir / "portable.flag").exists():
            return ejecutable_dir / "data"

        # 3. Directorio estándar según sistema operativo
        sistema = platform.system()

        if sistema == "Windows":
            local_app_data = os.getenv("LOCALAPPDATA")
            if local_app_data:
                return Path(local_app_data) / "Jarvis"
            return Path.home() / "AppData" / "Local" / "Jarvis"

        elif sistema == "Darwin":  # macOS (preparación futura)
            return Path.home() / "Library" / "Application Support" / "jarvis"

        else:
            # Linux / Unix
            xdg_data = os.getenv("XDG_DATA_HOME")
            if xdg_data:
                return Path(xdg_data) / "jarvis"
            return Path.home() / ".local" / "share" / "jarvis"

    def _directorio_proyecto(self) -> Path:
        """Devuelve el directorio raíz del proyecto (donde está main.py)."""
        # Desde nucleo/paths.py → subir dos niveles
        return Path(__file__).resolve().parent.parent

    # ─────────────────────────────────────────────────────────────────────────
    # RUTAS PRINCIPALES
    # ─────────────────────────────────────────────────────────────────────────

    @property
    def db_path(self) -> Path:
        """Ruta a jarvis.db — base de datos principal."""
        p = self.data_dir / "jarvis.db"
        return p

    @property
    def config_dir(self) -> Path:
        """Directorio de configuración portable de JARVIS."""
        p = self.data_dir / "config"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def logs_dir(self) -> Path:
        """Directorio de logs."""
        p = self.data_dir / "logs"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def log_path(self) -> Path:
        """Ruta al archivo de log principal."""
        return self.logs_dir / "jarvis.log"

    @property
    def models_dir(self) -> Path:
        """Directorio raíz de modelos ML."""
        p = self.data_dir / "models"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def wakeword_models_dir(self) -> Path:
        """Modelos de wake word."""
        p = self.models_dir / "wakeword"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def vad_models_dir(self) -> Path:
        """Modelos de VAD."""
        p = self.models_dir / "vad"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def speaker_models_dir(self) -> Path:
        """Modelos de identificación de hablante."""
        p = self.models_dir / "speaker"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def model_manifests_dir(self) -> Path:
        """Manifiestos de modelos."""
        p = self.models_dir / "manifests"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def voice_profiles_dir(self) -> Path:
        """Perfiles de voz de usuario."""
        p = self.data_dir / "voice" / "profiles"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def voice_profile_dir(self, profile_name: str = "owner") -> Path:
        """Directorio de un perfil de voz específico."""
        p = self.voice_profiles_dir / profile_name
        p.mkdir(parents=True, exist_ok=True)
        return p

    def voice_samples_dir(self, profile: str = "owner", category: str = "positive") -> Path:
        """
        Directorio de muestras de audio por categoría.

        Categorías: positive, negative, hard_negative, environment,
                    system_voice, validation
        """
        p = self.voice_profile_dir(profile) / category
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def backups_dir(self) -> Path:
        """Directorio de backups."""
        p = self.data_dir / "backups"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def calibration_dir(self) -> Path:
        """Perfiles de calibración de audio."""
        p = self.data_dir / "calibration"
        p.mkdir(parents=True, exist_ok=True)
        return p

    # ─────────────────────────────────────────────────────────────────────────
    # RUTAS LEGACY (compatibilidad con config.py existente)
    # ─────────────────────────────────────────────────────────────────────────

    @property
    def legacy_datos_dir(self) -> Path:
        """
        Ruta al directorio 'datos/' del proyecto original.
        Se usa para migrar archivos existentes (apps_index.json, audio_config.json, etc.)
        """
        return self._directorio_proyecto() / "datos"

    @property
    def legacy_db_path(self) -> Path:
        """Ruta a la DB original en datos/jarvis.db."""
        return self.legacy_datos_dir / "jarvis.db"

    # ─────────────────────────────────────────────────────────────────────────
    # MODO PORTABLE
    # ─────────────────────────────────────────────────────────────────────────

    @property
    def is_portable(self) -> bool:
        """True si JARVIS está corriendo en modo portable."""
        proyecto_raiz = self._directorio_proyecto()
        ejecutable_dir = Path(sys.executable).parent
        return (
            (proyecto_raiz / "portable.flag").exists()
            or (ejecutable_dir / "portable.flag").exists()
        )

    # ─────────────────────────────────────────────────────────────────────────
    # DIAGNÓSTICO
    # ─────────────────────────────────────────────────────────────────────────

    def resumen(self) -> dict:
        """Devuelve un resumen de todas las rutas resueltas (para diagnóstico)."""
        return {
            "data_dir": str(self.data_dir),
            "db_path": str(self.db_path),
            "config_dir": str(self.config_dir),
            "logs_dir": str(self.logs_dir),
            "models_dir": str(self.models_dir),
            "voice_profiles_dir": str(self.voice_profiles_dir),
            "backups_dir": str(self.backups_dir),
            "is_portable": self.is_portable,
            "platform": platform.system(),
            "env_override": os.getenv("JARVIS_DATA_DIR", ""),
        }

    def __repr__(self) -> str:
        return f"JarvisPaths(data_dir={self.data_dir!r}, portable={self.is_portable})"


# ─────────────────────────────────────────────────────────────────────────────
# INSTANCIA SINGLETON GLOBAL
# ─────────────────────────────────────────────────────────────────────────────

paths = JarvisPaths()
