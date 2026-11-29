# Simulador de Armas y Campo de Tiro — API v2 (FastAPI + JWT Supabase Auth)

Backend REST en Python (FastAPI) protegido con **JWT de Supabase Auth** y registro/inicio de sesión por correo electrónico, conectado a PostgreSQL en Supabase y listo para desplegar en Render.

## Endpoints públicos
- `GET /ping`: Estado del servidor y warm-up.
- `GET /armas`: Catálogo completo de 15 armas ordenadas por precio.
- `GET /ranking`: Top 10 global o filtrado con `?arma_id=1`.

## Autenticación (Correo + JWT)
- `POST /auth/registro`: Recibe `{ email, password, apodo }`, crea el usuario en Supabase Auth (`auth.users`) y su perfil en `public.jugadores` con arma inicial gratuita, y devuelve `access_token` (JWT) y `refresh_token`.
- `POST /auth/login`: Recibe `{ email, password }` y devuelve `access_token` (JWT), `refresh_token`, `jugador` y `armas_desbloqueadas`.
- `POST /auth/refresh`: Recibe `{ refresh_token }` y renueva el par de tokens JWT.

## Endpoints protegidos (`Authorization: Bearer <access_token>`)
- `GET /jugadores/me`: Perfil, saldo e inventario del jugador autenticado.
- `GET /jugadores/{jugador_id}/perfil`: Solo accesible para el propio dueño del token.
- `POST /jugadores/equipar`: Equipa un arma desbloqueada del jugador autenticado.
- `POST /partidas/finalizar`: Valida cadencia anti-trampas, guarda partida y suma monedas al jugador autenticado.
- `POST /tienda/comprar`: Descuenta monedas, desbloquea y equipa el arma del jugador autenticado.

## Despliegue en Render
1. Sube estos archivos a tu repositorio `angelvalentin-dev/simulador_armas_api` en GitHub.
2. Render redesplegará automáticamente usando `SUPABASE_URL` y `SUPABASE_SERVICE_KEY` (opcionalmente puedes definir `SUPABASE_ANON_KEY`).
3. Verifica en `/docs` usando el botón **Authorize** con el `access_token` devuelto por `/auth/registro` o `/auth/login`.
