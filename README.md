# Simulador de Armas y Campo de Tiro — API (FastAPI + Render + Supabase)

Backend REST en Python (FastAPI) encargado del catálogo de 15 armas, registro de jugadores, inventario, tienda, ranking global y validación anti-trampas contra PostgreSQL en Supabase.

## Archivos incluidos
- `main.py`: Servidor FastAPI con todos los endpoints.
- `requirements.txt`: Dependencias de Python.
- `render.yaml`: Configuración automática (Blueprint) para desplegar en Render.
- `.env.example`: Plantilla de variables de entorno para pruebas locales.
- `.gitignore`: Exclusiones estándar para Git.

## Despliegue rápido en Render
1. Sube estos archivos a un repositorio en GitHub.
2. En Render elige **New → Blueprint** (o **New → Web Service**) y conecta el repositorio.
3. Confirma las variables de entorno:
   - `SUPABASE_URL`: `https://mutsskjrcquldmujbytd.supabase.co`
   - `SUPABASE_SERVICE_KEY`: copia la clave `service_role` desde Supabase (`Project Settings → API Keys`).
4. Verifica el despliegue abriendo `https://TU-SERVICIO.onrender.com/ping` o la documentación interactiva en `/docs`.

## Ejecución local
```bash
python -m venv .venv
source .venv/bin/activate  # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env       # Completa SUPABASE_SERVICE_KEY
uvicorn main:app --reload
```

## Endpoints disponibles
- `GET /ping`: Estado del servidor y warm-up.
- `GET /armas`: Catálogo completo de 15 armas ordenadas por precio.
- `POST /jugadores/registrar`: Crea jugador y asigna el arma inicial gratuita.
- `GET /jugadores/{jugador_id}/perfil`: Perfil, saldo e inventario desbloqueado.
- `POST /jugadores/equipar`: Equipa un arma ya desbloqueada en el inventario.
- `POST /partidas/finalizar`: Valida cadencia/estadísticas, guarda partida y suma monedas.
- `POST /tienda/comprar`: Descuenta monedas, desbloquea y equipa el arma.
- `GET /ranking`: Top 10 global o filtrado con `?arma_id=1`.
