import os
from typing import Optional
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from supabase import Client, create_client

load_dotenv()

app = FastAPI(title="Simulador de Armas API", version="1.0.0")

# Permitir peticiones desde la app Flutter y pruebas locales
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY")

if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("Faltan las variables de entorno SUPABASE_URL o SUPABASE_SERVICE_KEY")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)


class RegistroJugador(BaseModel):
    apodo: str = Field(..., min_length=2, max_length=40)


class FinPartida(BaseModel):
    jugador_id: str
    arma_id: int
    puntaje: int = Field(..., ge=0)
    disparos_totales: int = Field(..., ge=0)
    aciertos: int = Field(..., ge=0)
    tiros_al_centro: int = Field(0, ge=0)
    duracion_seg: int = Field(..., ge=5, le=120)


class CompraArma(BaseModel):
    jugador_id: str
    arma_id: int


class EquiparArma(BaseModel):
    jugador_id: str
    arma_id: int


@app.get("/")
def raiz():
    return {"servicio": "Simulador de Armas API", "status": "activo"}


@app.get("/ping")
def ping():
    return {"status": "activo"}


@app.get("/armas")
def listar_armas():
    res = supabase.table("armas").select("*").order("precio").order("id").execute()
    return res.data


@app.post("/jugadores/registrar")
def registrar_jugador(datos: RegistroJugador):
    apodo_limpio = datos.apodo.strip()
    if len(apodo_limpio) < 2:
        raise HTTPException(status_code=400, detail="El apodo debe tener al menos 2 caracteres")

    # Verificar si el apodo ya existe
    existente = supabase.table("jugadores").select("*").eq("apodo", apodo_limpio).execute()
    if existente.data:
        raise HTTPException(status_code=409, detail="Ese apodo ya está registrado")

    # Buscar arma inicial gratuita (precio = 0)
    arma_inicial = supabase.table("armas").select("id").eq("precio", 0).limit(1).execute()
    arma_id = arma_inicial.data[0]["id"] if arma_inicial.data else None

    nuevo = {
        "apodo": apodo_limpio,
        "monedas": 0,
        "arma_equipada_id": arma_id,
    }
    res = supabase.table("jugadores").insert(nuevo).execute()
    jugador = res.data[0]

    if arma_id is not None:
        supabase.table("inventario_jugadores").insert({
            "jugador_id": jugador["id"],
            "arma_id": arma_id,
        }).execute()

    return jugador


@app.get("/jugadores/{jugador_id}/perfil")
def obtener_perfil(jugador_id: str):
    jug = supabase.table("jugadores").select("*").eq("id", jugador_id).execute()
    if not jug.data:
        raise HTTPException(status_code=404, detail="Jugador no encontrado")

    inv = supabase.table("inventario_jugadores").select("arma_id").eq("jugador_id", jugador_id).execute()
    armas_ids = [item["arma_id"] for item in inv.data]

    return {
        "jugador": jug.data[0],
        "armas_desbloqueadas": armas_ids,
    }


@app.post("/jugadores/equipar")
def equipar_arma(datos: EquiparArma):
    # Confirmar que el jugador posee el arma antes de equiparla
    tiene = (
        supabase.table("inventario_jugadores")
        .select("id")
        .eq("jugador_id", datos.jugador_id)
        .eq("arma_id", datos.arma_id)
        .execute()
    )
    if not tiene.data:
        raise HTTPException(status_code=403, detail="No tienes esta arma desbloqueada")

    supabase.table("jugadores").update({"arma_equipada_id": datos.arma_id}).eq("id", datos.jugador_id).execute()
    return {"mensaje": "Arma equipada", "arma_equipada_id": datos.arma_id}


@app.post("/partidas/finalizar")
def finalizar_partida(datos: FinPartida):
    if datos.aciertos > datos.disparos_totales or datos.tiros_al_centro > datos.aciertos:
        raise HTTPException(status_code=400, detail="Estadísticas inconsistentes")

    # Validar cadencia real del arma (anti-trampas)
    arma_res = supabase.table("armas").select("cadencia_ms").eq("id", datos.arma_id).execute()
    if not arma_res.data:
        raise HTTPException(status_code=404, detail="Arma no encontrada")

    cadencia_ms = arma_res.data[0]["cadencia_ms"]
    max_disparos_posibles = int((datos.duracion_seg * 1000) / cadencia_ms) + 5
    if datos.disparos_totales > max_disparos_posibles:
        raise HTTPException(status_code=400, detail="Cadencia de disparo fuera de límites")

    # Validar que el jugador exista
    jug_res = supabase.table("jugadores").select("monedas").eq("id", datos.jugador_id).execute()
    if not jug_res.data:
        raise HTTPException(status_code=404, detail="Jugador no encontrado")

    # Calcular recompensa: monedas = puntaje / 10 + tiros_al_centro * 5
    monedas_ganadas = (datos.puntaje // 10) + (datos.tiros_al_centro * 5)

    # Registrar partida y actualizar saldo
    supabase.table("partidas").insert(datos.model_dump()).execute()

    nuevo_saldo = jug_res.data[0]["monedas"] + monedas_ganadas
    supabase.table("jugadores").update({"monedas": nuevo_saldo}).eq("id", datos.jugador_id).execute()

    precision = round((datos.aciertos / datos.disparos_totales) * 100, 1) if datos.disparos_totales > 0 else 0.0
    return {
        "mensaje": "Partida guardada",
        "precision_porcentaje": precision,
        "monedas_ganadas": monedas_ganadas,
        "saldo_actual": nuevo_saldo,
    }


@app.post("/tienda/comprar")
def comprar_arma(datos: CompraArma):
    jug_res = supabase.table("jugadores").select("monedas").eq("id", datos.jugador_id).execute()
    arma_res = supabase.table("armas").select("id, nombre, precio").eq("id", datos.arma_id).execute()

    if not jug_res.data or not arma_res.data:
        raise HTTPException(status_code=404, detail="Jugador o arma no encontrados")

    # Verificar si ya la posee
    ya_tiene = (
        supabase.table("inventario_jugadores")
        .select("id")
        .eq("jugador_id", datos.jugador_id)
        .eq("arma_id", datos.arma_id)
        .execute()
    )
    if ya_tiene.data:
        raise HTTPException(status_code=400, detail="Ya tienes esta arma desbloqueada")

    precio = arma_res.data[0]["precio"]
    monedas_actuales = jug_res.data[0]["monedas"]
    if monedas_actuales < precio:
        raise HTTPException(status_code=400, detail="Monedas insuficientes")

    nuevo_saldo = monedas_actuales - precio
    supabase.table("jugadores").update({
        "monedas": nuevo_saldo,
        "arma_equipada_id": datos.arma_id,
    }).eq("id", datos.jugador_id).execute()

    supabase.table("inventario_jugadores").insert({
        "jugador_id": datos.jugador_id,
        "arma_id": datos.arma_id,
    }).execute()

    return {
        "mensaje": f"Arma '{arma_res.data[0]['nombre']}' comprada y equipada",
        "saldo_restante": nuevo_saldo,
    }


@app.get("/ranking")
def obtener_ranking(arma_id: Optional[int] = None):
    consulta = supabase.table("partidas").select(
        "puntaje, aciertos, disparos_totales, tiros_al_centro, jugadores(apodo), armas(nombre)"
    )
    if arma_id is not None:
        consulta = consulta.eq("arma_id", arma_id)
    res = consulta.order("puntaje", desc=True).limit(10).execute()
    return res.data
