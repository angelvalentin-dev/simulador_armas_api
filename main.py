import os
from typing import Optional
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field
from supabase import Client, create_client

load_dotenv()

app = FastAPI(
    title="Simulador de Armas API",
    version="2.0.0",
    description="API REST protegida con JWT de Supabase Auth y registro por correo electrónico.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_SERVICE_KEY = os.environ.get("SUPABASE_SERVICE_KEY")
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY") or SUPABASE_SERVICE_KEY

if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
    raise RuntimeError(
        "Faltan las variables de entorno SUPABASE_URL o SUPABASE_SERVICE_KEY"
    )

# Cliente administrativo exclusivamente para consultas DB y Auth Admin (sin mutar sesión)
supabase_admin: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
bearer_scheme = HTTPBearer(auto_error=False)


def _nuevo_cliente_auth() -> Client:
    """Crea un cliente aislado por petición para evitar contaminación de sesión JWT entre usuarios."""
    return create_client(SUPABASE_URL, SUPABASE_ANON_KEY)


# ---------------- Modelos Pydantic ----------------

class RegistroCorreo(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)
    apodo: str = Field(..., min_length=2, max_length=40)


class LoginCorreo(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(..., min_length=10)


class FinPartida(BaseModel):
    jugador_id: Optional[str] = None
    arma_id: int
    puntaje: int = Field(..., ge=0)
    disparos_totales: int = Field(..., ge=0)
    aciertos: int = Field(..., ge=0)
    tiros_al_centro: int = Field(0, ge=0)
    duracion_seg: int = Field(..., ge=5, le=120)


class CompraArma(BaseModel):
    jugador_id: Optional[str] = None
    arma_id: int


class EquiparArma(BaseModel):
    jugador_id: Optional[str] = None
    arma_id: int


# ---------------- Helpers de perfil y JWT ----------------

def _asegurar_perfil_jugador(auth_user_id: str, email: str, apodo_fallback: Optional[str] = None) -> dict:
    res = (
        supabase_admin.table("jugadores")
        .select("*")
        .eq("auth_user_id", auth_user_id)
        .limit(1)
        .execute()
    )
    if res.data:
        return res.data[0]

    # Respaldo por si el usuario fue creado antes del trigger
    arma_inicial = (
        supabase_admin.table("armas").select("id").eq("precio", 0).order("id").limit(1).execute()
    )
    arma_id = arma_inicial.data[0]["id"] if arma_inicial.data else None
    apodo = (apodo_fallback or email.split("@")[0])[:40]

    insert_res = (
        supabase_admin.table("jugadores")
        .insert({
            "auth_user_id": auth_user_id,
            "email": email,
            "apodo": apodo,
            "monedas": 0,
            "arma_equipada_id": arma_id,
        })
        .execute()
    )
    jugador = insert_res.data[0]
    if arma_id is not None:
        supabase_admin.table("inventario_jugadores").insert({
            "jugador_id": jugador["id"],
            "arma_id": arma_id,
        }).execute()
    return jugador


def _obtener_armas_desbloqueadas(jugador_id: str) -> list[int]:
    inv = (
        supabase_admin.table("inventario_jugadores")
        .select("arma_id")
        .eq("jugador_id", jugador_id)
        .execute()
    )
    return [item["arma_id"] for item in inv.data]


def obtener_jugador_actual(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> dict:
    """Valida el Bearer JWT contra Supabase Auth y retorna la fila del jugador autenticado."""
    if creds is None or creds.scheme.lower() != "bearer" or not creds.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Se requiere un token JWT (Authorization: Bearer <token>)",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = creds.credentials
    try:
        auth_client = _nuevo_cliente_auth()
        user_resp = auth_client.auth.get_user(token)
        user = getattr(user_resp, "user", None)
        if user is None:
            raise ValueError("Usuario no encontrado para el token")
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token JWT inválido o expirado",
            headers={"WWW-Authenticate": "Bearer"},
        )

    meta = getattr(user, "user_metadata", None) or {}
    return _asegurar_perfil_jugador(
        auth_user_id=str(user.id),
        email=str(user.email or ""),
        apodo_fallback=meta.get("apodo"),
    )


# ---------------- Endpoints Públicos ----------------

@app.get("/")
def raiz():
    return {
        "servicio": "Simulador de Armas API",
        "version": "2.0.0",
        "auth": "Supabase JWT (Bearer)",
        "status": "activo",
    }


@app.get("/ping")
def ping():
    return {"status": "activo"}


@app.get("/armas")
def listar_armas():
    res = supabase_admin.table("armas").select("*").order("precio").order("id").execute()
    return res.data


@app.get("/ranking")
def obtener_ranking(arma_id: Optional[int] = None):
    consulta = supabase_admin.table("partidas").select(
        "jugador_id, puntaje, aciertos, disparos_totales, tiros_al_centro, jugadores(apodo), armas(nombre)"
    )
    if arma_id is not None:
        consulta = consulta.eq("arma_id", arma_id)
    res = consulta.order("puntaje", desc=True).order("tiros_al_centro", desc=True).limit(200).execute()

    # Mantener únicamente la mejor partida de cada jugador (sin duplicados en el ranking)
    vistos: set[str] = set()
    ranking_unico = []
    for fila in res.data:
        jid = fila.get("jugador_id")
        if not jid or jid in vistos:
            continue
        vistos.add(jid)
        ranking_unico.append({
            "puntaje": fila["puntaje"],
            "aciertos": fila["aciertos"],
            "disparos_totales": fila["disparos_totales"],
            "tiros_al_centro": fila["tiros_al_centro"],
            "jugadores": fila["jugadores"],
            "armas": fila["armas"],
        })
        if len(ranking_unico) >= 10:
            break
    return ranking_unico


# ---------------- Autenticación por Correo + JWT ----------------

@app.post("/auth/registro")
def registrar_con_correo(datos: RegistroCorreo):
    email_limpio = str(datos.email).strip().lower()
    apodo_limpio = datos.apodo.strip()
    if len(apodo_limpio) < 2:
        raise HTTPException(status_code=400, detail="El apodo debe tener al menos 2 caracteres")

    # Validar disponibilidad de apodo y correo
    if supabase_admin.table("jugadores").select("id").eq("apodo", apodo_limpio).execute().data:
        raise HTTPException(status_code=409, detail="Ese apodo ya está registrado")
    if supabase_admin.table("jugadores").select("id").eq("email", email_limpio).execute().data:
        raise HTTPException(status_code=409, detail="Ese correo electrónico ya está registrado")

    # Crear usuario en Supabase Auth (email_confirm=True permite inicio inmediato en la app)
    try:
        creado = supabase_admin.auth.admin.create_user({
            "email": email_limpio,
            "password": datos.password,
            "email_confirm": True,
            "user_metadata": {"apodo": apodo_limpio},
        })
        user = getattr(creado, "user", None)
        if user is None:
            raise HTTPException(status_code=500, detail="No se pudo crear la cuenta en Supabase Auth")
    except HTTPException:
        raise
    except Exception as e:
        msg = str(e)
        if "already" in msg.lower() or "registered" in msg.lower() or "exists" in msg.lower():
            raise HTTPException(status_code=409, detail="Ese correo electrónico ya está registrado")
        raise HTTPException(status_code=400, detail=f"Error al registrar cuenta: {msg}")

    # Obtener sesión JWT real de Supabase Auth
    try:
        auth_client = _nuevo_cliente_auth()
        sesion_resp = auth_client.auth.sign_in_with_password({
            "email": email_limpio,
            "password": datos.password,
        })
        session = getattr(sesion_resp, "session", None)
        if session is None:
            raise HTTPException(status_code=500, detail="No se pudo emitir el token JWT")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al emitir token JWT: {e}")

    jugador = _asegurar_perfil_jugador(
        auth_user_id=str(user.id),
        email=email_limpio,
        apodo_fallback=apodo_limpio,
    )
    armas_ids = _obtener_armas_desbloqueadas(jugador["id"])

    return {
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "token_type": "bearer",
        "jugador": jugador,
        "armas_desbloqueadas": armas_ids,
    }


@app.post("/auth/login")
def login_con_correo(datos: LoginCorreo):
    email_limpio = str(datos.email).strip().lower()
    try:
        auth_client = _nuevo_cliente_auth()
        resp = auth_client.auth.sign_in_with_password({
            "email": email_limpio,
            "password": datos.password,
        })
        session = getattr(resp, "session", None)
        user = getattr(resp, "user", None)
        if session is None or user is None:
            raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos")

    meta = getattr(user, "user_metadata", None) or {}
    jugador = _asegurar_perfil_jugador(
        auth_user_id=str(user.id),
        email=email_limpio,
        apodo_fallback=meta.get("apodo"),
    )
    armas_ids = _obtener_armas_desbloqueadas(jugador["id"])

    return {
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "token_type": "bearer",
        "jugador": jugador,
        "armas_desbloqueadas": armas_ids,
    }


@app.post("/auth/refresh")
def refrescar_token(datos: RefreshTokenRequest):
    try:
        auth_client = _nuevo_cliente_auth()
        resp = auth_client.auth.refresh_session(datos.refresh_token)
        session = getattr(resp, "session", None)
        if session is None:
            raise ValueError("Sesión inválida")
    except Exception:
        raise HTTPException(status_code=401, detail="Refresh token inválido o expirado")

    return {
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "token_type": "bearer",
    }


# ---------------- Endpoints Protegidos con JWT ----------------

@app.get("/jugadores/me")
def obtener_mi_perfil(jugador: dict = Depends(obtener_jugador_actual)):
    return {
        "jugador": jugador,
        "armas_desbloqueadas": _obtener_armas_desbloqueadas(jugador["id"]),
    }


@app.get("/jugadores/{jugador_id}/perfil")
def obtener_perfil(jugador_id: str, jugador: dict = Depends(obtener_jugador_actual)):
    if jugador_id != jugador["id"]:
        raise HTTPException(status_code=403, detail="No tienes permiso para ver este perfil")
    return {
        "jugador": jugador,
        "armas_desbloqueadas": _obtener_armas_desbloqueadas(jugador["id"]),
    }


@app.post("/jugadores/equipar")
def equipar_arma(datos: EquiparArma, jugador: dict = Depends(obtener_jugador_actual)):
    jugador_id = jugador["id"]
    tiene = (
        supabase_admin.table("inventario_jugadores")
        .select("id")
        .eq("jugador_id", jugador_id)
        .eq("arma_id", datos.arma_id)
        .execute()
    )
    if not tiene.data:
        raise HTTPException(status_code=403, detail="No tienes esta arma desbloqueada")

    supabase_admin.table("jugadores").update({"arma_equipada_id": datos.arma_id}).eq("id", jugador_id).execute()
    return {"mensaje": "Arma equipada", "arma_equipada_id": datos.arma_id}


@app.post("/partidas/finalizar")
def finalizar_partida(datos: FinPartida, jugador: dict = Depends(obtener_jugador_actual)):
    if datos.aciertos > datos.disparos_totales or datos.tiros_al_centro > datos.aciertos:
        raise HTTPException(status_code=400, detail="Estadísticas inconsistentes")

    arma_res = supabase_admin.table("armas").select("cadencia_ms").eq("id", datos.arma_id).execute()
    if not arma_res.data:
        raise HTTPException(status_code=404, detail="Arma no encontrada")

    cadencia_ms = arma_res.data[0]["cadencia_ms"]
    max_disparos_posibles = int((datos.duracion_seg * 1000) / cadencia_ms) + 5
    if datos.disparos_totales > max_disparos_posibles:
        raise HTTPException(status_code=400, detail="Cadencia de disparo fuera de límites")

    jugador_id = jugador["id"]
    monedas_ganadas = (datos.puntaje // 10) + (datos.tiros_al_centro * 5)

    payload = datos.model_dump()
    payload["jugador_id"] = jugador_id
    supabase_admin.table("partidas").insert(payload).execute()

    nuevo_saldo = jugador["monedas"] + monedas_ganadas
    supabase_admin.table("jugadores").update({"monedas": nuevo_saldo}).eq("id", jugador_id).execute()

    precision = round((datos.aciertos / datos.disparos_totales) * 100, 1) if datos.disparos_totales > 0 else 0.0
    return {
        "mensaje": "Partida guardada",
        "precision_porcentaje": precision,
        "monedas_ganadas": monedas_ganadas,
        "saldo_actual": nuevo_saldo,
    }


@app.post("/tienda/comprar")
def comprar_arma(datos: CompraArma, jugador: dict = Depends(obtener_jugador_actual)):
    jugador_id = jugador["id"]
    arma_res = supabase_admin.table("armas").select("id, nombre, precio").eq("id", datos.arma_id).execute()
    if not arma_res.data:
        raise HTTPException(status_code=404, detail="Arma no encontrada")

    ya_tiene = (
        supabase_admin.table("inventario_jugadores")
        .select("id")
        .eq("jugador_id", jugador_id)
        .eq("arma_id", datos.arma_id)
        .execute()
    )
    if ya_tiene.data:
        raise HTTPException(status_code=400, detail="Ya tienes esta arma desbloqueada")

    precio = arma_res.data[0]["precio"]
    monedas_actuales = jugador["monedas"]
    if monedas_actuales < precio:
        raise HTTPException(status_code=400, detail="Monedas insuficientes")

    nuevo_saldo = monedas_actuales - precio
    supabase_admin.table("jugadores").update({
        "monedas": nuevo_saldo,
        "arma_equipada_id": datos.arma_id,
    }).eq("id", jugador_id).execute()

    supabase_admin.table("inventario_jugadores").insert({
        "jugador_id": jugador_id,
        "arma_id": datos.arma_id,
    }).execute()

    return {
        "mensaje": f"Arma '{arma_res.data[0]['nombre']}' comprada y equipada",
        "saldo_restante": nuevo_saldo,
    }
