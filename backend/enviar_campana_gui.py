"""
Interfaz gráfica para enviar una campaña de correos con progreso en vivo.

Qué muestra
-----------
- Barra de progreso con porcentaje.
- Contadores: enviados, fallidos, pendientes, total.
- Tiempo transcurrido y estimación de cuánto falta (ETA).
- Ritmo actual (correos por minuto) y último correo enviado.
- Registro en vivo de cada envío.

Uso
---
    python enviar_campana_gui.py

Cómo funciona
-------------
El envío corre en un hilo aparte para que la ventana siga respondiendo. El hilo
publica cada resultado en una cola; la ventana la vacía cada 120 ms y actualiza
los widgets. Se puede pausar, reanudar y detener (lo enviado queda registrado en
email_log, así que se puede retomar después).

Requiere únicamente tkinter (incluido con Python). No usa dependencias nuevas.
"""
from __future__ import annotations

import asyncio
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from datetime import datetime, timedelta

import psycopg2
from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from campana_contenido import CAMPAIGN, construir_correo  # noqa: E402
from email_utils import _send_email_sync  # noqa: E402
import brevo_client  # noqa: E402
from email.header import Header  # noqa: E402
from email.mime.multipart import MIMEMultipart  # noqa: E402
from email.mime.text import MIMEText  # noqa: E402

def transporte_listo() -> tuple[bool, str]:
    """
    ¿Hay con qué enviar? Brevo (HTTPS) o SMTP como respaldo.

    Antes el script exigía SMTP_USER/SMTP_PASS aunque Brevo estuviera
    configurado, así que no arrancaba si faltaba la contraseña de Gmail.
    """
    if brevo_client.brevo_configurado():
        return True, "Brevo (API)"
    if SMTP_USER and SMTP_PASS:
        return True, "Gmail (SMTP)"
    return False, "ni BREVO_API_KEY ni SMTP_USER/SMTP_PASS"


SMTP_USER = os.getenv("SMTP_USER") or ""
SMTP_PASS = os.getenv("SMTP_PASSWORD") or os.getenv("SMTP_PASS") or ""

# Paleta de la ventana (misma familia que el correo, para coherencia)
BG = "#0b1220"
PANEL = "#111c33"
PANEL_2 = "#16233f"
AMBAR = "#f59e0b"
TEXTO = "#e2e8f0"
TENUE = "#94a3b8"
VERDE = "#10b981"
ROJO = "#ef4444"


# ─── Datos ───────────────────────────────────────────────────────────────────
def conectar():
    return psycopg2.connect(os.getenv("DATABASE_URL"))


def asegurar_tabla():
    con = conectar()
    cur = con.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS email_log (
            id SERIAL PRIMARY KEY,
            email VARCHAR(320) NOT NULL,
            campaign VARCHAR(80) NOT NULL,
            estado VARCHAR(20) NOT NULL,
            error TEXT,
            enviado_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (email, campaign)
        )
    """)
    con.commit()
    con.close()


def listar_destinatarios(reanudar: bool) -> list[tuple[str, str, int, bool]]:
    con = conectar()
    cur = con.cursor()
    filtro = """
      AND NOT EXISTS (
          SELECT 1 FROM email_log l
          WHERE l.email = u.email AND l.campaign = %s AND l.estado = 'ok'
      )
    """ if reanudar else ""
    cur.execute(f"""
        SELECT u.email,
               COALESCE(NULLIF(TRIM(u.full_name), ''), '') AS nombre,
               COALESCE(u.credits, 0) AS creditos,
               COALESCE(u.is_premium, false) AS es_premium
        FROM users u
        WHERE u.email IS NOT NULL AND u.email <> '' AND u.email LIKE '%%@%%'
          AND COALESCE(u.status, 'active') = 'active'
          {filtro}
        ORDER BY u.id
    """, (CAMPAIGN,) if reanudar else ())
    filas = cur.fetchall()
    con.close()
    return filas


def registrar(email: str, estado: str, error: str | None = None, intentos: int = 3) -> bool:
    """Registra el envío reconectando si Supabase cerró la conexión."""
    for n in range(1, intentos + 1):
        try:
            con = conectar()
            cur = con.cursor()
            cur.execute("""
                INSERT INTO email_log (email, campaign, estado, error)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (email, campaign) DO UPDATE
                SET estado = EXCLUDED.estado, error = EXCLUDED.error, enviado_at = NOW()
            """, (email, CAMPAIGN, estado, error))
            con.commit()
            con.close()
            return True
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            time.sleep(2 * n)
        except Exception:
            return False
    return False


def construir_msg(email: str, asunto: str, html: str) -> MIMEMultipart:
    msg = MIMEMultipart()
    msg["From"] = f"Bot DNI <{SMTP_USER}>"
    msg["To"] = email
    msg["Subject"] = Header(asunto, "utf-8")
    msg.attach(MIMEText(html, "html", "utf-8"))
    return msg


def formato_duracion(segundos: float) -> str:
    if segundos < 0 or segundos != segundos:  # negativo o NaN
        return "—"
    segundos = int(segundos)
    if segundos < 60:
        return f"{segundos}s"
    m, s = divmod(segundos, 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"


# ─── Ventana ─────────────────────────────────────────────────────────────────
class VentanaCampana(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Bot DNI · Envío de campaña")
        self.geometry("880x700")
        self.minsize(760, 620)
        self.configure(bg=BG)

        # Estado del envío
        self.cola: queue.Queue = queue.Queue()
        self.hilo: threading.Thread | None = None
        self.pausado = threading.Event()
        self.detener = threading.Event()
        self.pausado.clear()

        self.total = 0
        self.enviados = 0
        self.fallidos = 0
        self.inicio: float | None = None
        self.ultimo_email = "—"
        self.en_marcha = False

        self._construir_ui()
        self._cargar_resumen()
        self.after(120, self._procesar_cola)

    # ── Construcción de la interfaz ─────────────────────────────────────────
    def _construir_ui(self):
        # Encabezado
        cab = tk.Frame(self, bg=BG)
        cab.pack(fill="x", padx=26, pady=(22, 8))
        tk.Label(cab, text="BOT DNI", bg=BG, fg=AMBAR,
                 font=("Segoe UI", 11, "bold")).pack(anchor="w")
        tk.Label(cab, text="Envío de campaña", bg=BG, fg="#ffffff",
                 font=("Segoe UI", 22, "bold")).pack(anchor="w", pady=(2, 0))
        self.lbl_campana = tk.Label(cab, text=f"Campaña: {CAMPAIGN}", bg=BG, fg=TENUE,
                                    font=("Consolas", 9))
        self.lbl_campana.pack(anchor="w", pady=(4, 0))

        # Panel de métricas
        met = tk.Frame(self, bg=PANEL)
        met.pack(fill="x", padx=26, pady=(14, 10))
        self.metricas = {}
        for clave, etiqueta in [
            ("enviados", "ENVIADOS"), ("fallidos", "FALLIDOS"),
            ("pendientes", "PENDIENTES"), ("total", "TOTAL"),
        ]:
            celda = tk.Frame(met, bg=PANEL)
            celda.pack(side="left", expand=True, fill="both", pady=16)
            valor = tk.Label(celda, text="0", bg=PANEL, fg="#ffffff",
                             font=("Segoe UI", 24, "bold"))
            valor.pack()
            tk.Label(celda, text=etiqueta, bg=PANEL, fg=TENUE,
                     font=("Segoe UI", 8, "bold")).pack()
            self.metricas[clave] = valor

        # Barra de progreso
        prog = tk.Frame(self, bg=BG)
        prog.pack(fill="x", padx=26)
        self.lbl_pct = tk.Label(prog, text="0 %", bg=BG, fg=AMBAR,
                                font=("Segoe UI", 13, "bold"))
        self.lbl_pct.pack(anchor="w")
        estilo = ttk.Style(self)
        estilo.theme_use("clam")
        estilo.configure("Azul.Horizontal.TProgressbar",
                         troughcolor=PANEL, background=AMBAR,
                         bordercolor=PANEL, lightcolor=AMBAR, darkcolor=AMBAR,
                         thickness=14)
        self.barra = ttk.Progressbar(prog, style="Azul.Horizontal.TProgressbar",
                                     maximum=100, value=0)
        self.barra.pack(fill="x", pady=(6, 0))

        # Tiempos
        tiempos = tk.Frame(self, bg=BG)
        tiempos.pack(fill="x", padx=26, pady=(12, 4))
        self.lbl_transcurrido = tk.Label(tiempos, text="Transcurrido: —", bg=BG,
                                         fg=TEXTO, font=("Consolas", 10))
        self.lbl_transcurrido.pack(side="left")
        self.lbl_eta = tk.Label(tiempos, text="Falta: —", bg=BG, fg=AMBAR,
                                font=("Consolas", 10, "bold"))
        self.lbl_eta.pack(side="right")

        # Ritmo + último
        info = tk.Frame(self, bg=BG)
        info.pack(fill="x", padx=26, pady=(0, 10))
        self.lbl_ritmo = tk.Label(info, text="Ritmo: —", bg=BG, fg=TENUE,
                                  font=("Consolas", 9))
        self.lbl_ritmo.pack(side="left")
        self.lbl_ultimo = tk.Label(info, text="Último: —", bg=BG, fg=TENUE,
                                   font=("Consolas", 9))
        self.lbl_ultimo.pack(side="right")

        # Botones
        bot = tk.Frame(self, bg=BG)
        bot.pack(fill="x", padx=26, pady=(4, 10))
        self.btn_iniciar = self._boton(bot, "Iniciar envío", self._iniciar, AMBAR, BG)
        self.btn_iniciar.pack(side="left")
        self.btn_pausa = self._boton(bot, "Pausar", self._pausar, PANEL_2, TEXTO)
        self.btn_pausa.pack(side="left", padx=8)
        self.btn_detener = self._boton(bot, "Detener", self._detener, PANEL_2, TEXTO)
        self.btn_detener.pack(side="left")
        self.btn_pausa.configure(state="disabled")
        self.btn_detener.configure(state="disabled")

        # Opciones
        opc = tk.Frame(self, bg=BG)
        opc.pack(fill="x", padx=26, pady=(0, 8))
        self.var_reanudar = tk.BooleanVar(value=True)
        tk.Checkbutton(
            opc, text="Saltar a quienes ya recibieron este correo",
            variable=self.var_reanudar, bg=BG, fg=TENUE, selectcolor=PANEL,
            activebackground=BG, activeforeground=TEXTO,
            font=("Segoe UI", 9), borderwidth=0, highlightthickness=0,
        ).pack(side="left")

        # Registro
        marco = tk.Frame(self, bg=PANEL)
        marco.pack(fill="both", expand=True, padx=26, pady=(6, 22))
        tk.Label(marco, text="REGISTRO", bg=PANEL, fg=TENUE,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=14, pady=(10, 4))
        cont = tk.Frame(marco, bg=PANEL)
        cont.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        scroll = tk.Scrollbar(cont)
        scroll.pack(side="right", fill="y")
        self.log = tk.Text(cont, bg=PANEL, fg=TEXTO, insertbackground=TEXTO,
                           relief="flat", font=("Consolas", 9), wrap="none",
                           yscrollcommand=scroll.set, state="disabled")
        self.log.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.log.yview)
        self.log.tag_config("ok", foreground=VERDE)
        self.log.tag_config("err", foreground=ROJO)
        self.log.tag_config("info", foreground=TENUE)
        self.log.tag_config("hito", foreground=AMBAR)

    def _boton(self, padre, texto, comando, fondo, color):
        return tk.Button(padre, text=texto, command=comando, bg=fondo, fg=color,
                         activebackground=fondo, activeforeground=color,
                         relief="flat", font=("Segoe UI", 10, "bold"),
                         padx=18, pady=9, cursor="hand2", borderwidth=0)

    # ── Utilidades de la ventana ────────────────────────────────────────────
    def _escribir(self, texto: str, tag: str = "info"):
        self.log.configure(state="normal")
        self.log.insert("end", texto + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def _cargar_resumen(self):
        """Al abrir, muestra cuántos destinatarios hay."""
        try:
            asegurar_tabla()
            pendientes = len(listar_destinatarios(self.var_reanudar.get()))
            self.total = pendientes
            self.metricas["total"].configure(text=str(pendientes))
            self.metricas["pendientes"].configure(text=str(pendientes))
            self._escribir(f"Listo. {pendientes} destinatarios por enviar.", "hito")
            if pendientes == 0:
                self._escribir("Nadie pendiente: esta campaña ya se envió completa.", "info")
        except Exception as e:
            self._escribir(f"No se pudo leer la base de datos: {e}", "err")

    def _refrescar_metricas(self):
        pendientes = max(self.total - self.enviados - self.fallidos, 0)
        self.metricas["enviados"].configure(text=str(self.enviados))
        self.metricas["fallidos"].configure(text=str(self.fallidos))
        self.metricas["pendientes"].configure(text=str(pendientes))
        pct = (self.enviados + self.fallidos) / self.total * 100 if self.total else 0
        self.barra["value"] = pct
        self.lbl_pct.configure(text=f"{pct:.0f} %")

        if self.inicio:
            transcurrido = time.time() - self.inicio
            self.lbl_transcurrido.configure(text=f"Transcurrido: {formato_duracion(transcurrido)}")
            hechos = self.enviados + self.fallidos
            if hechos and transcurrido > 2:
                por_correo = transcurrido / hechos
                restantes = max(self.total - hechos, 0)
                self.lbl_eta.configure(text=f"Falta: {formato_duracion(por_correo * restantes)}")
                ritmo = 60 / por_correo
                self.lbl_ritmo.configure(text=f"Ritmo: {ritmo:.0f} correos/min")
        self.lbl_ultimo.configure(text=f"Último: {self.ultimo_email}")

    # ── Control del envío ───────────────────────────────────────────────────
    def _iniciar(self):
        if self.en_marcha:
            return
        listo, medio = transporte_listo()
        if not listo:
            messagebox.showerror("Falta configuración",
                                 f"No hay BREVO_API_KEY ni SMTP_USER/SMTP_PASS en .env ({medio})")
            return

        try:
            destinatarios = listar_destinatarios(self.var_reanudar.get())
        except Exception as e:
            messagebox.showerror("Error de base de datos", str(e))
            return

        if not destinatarios:
            messagebox.showinfo("Nada que enviar",
                                "No hay destinatarios pendientes en esta campaña.")
            return

        if not messagebox.askyesno(
            "Confirmar envío",
            f"Se enviarán {len(destinatarios)} correos.\n\n"
            f"Con una pausa de 6 s tardará aproximadamente "
            f"{formato_duracion(len(destinatarios) * 6)}.\n\n¿Continuar?",
        ):
            return

        self.total = len(destinatarios)
        self.enviados = self.fallidos = 0
        self.inicio = time.time()
        self.en_marcha = True
        self.detener.clear()
        self.pausado.clear()
        self.metricas["total"].configure(text=str(self.total))
        self._refrescar_metricas()
        self._escribir(f"── Iniciando envío a {self.total} destinatarios ──", "hito")

        self.btn_iniciar.configure(state="disabled")
        self.btn_pausa.configure(state="normal", text="Pausar")
        self.btn_detener.configure(state="normal")

        self.hilo = threading.Thread(target=self._trabajo, args=(destinatarios,),
                                     daemon=True)
        self.hilo.start()

    def _pausar(self):
        if self.pausado.is_set():
            self.pausado.clear()
            self.btn_pausa.configure(text="Pausar")
            self.cola.put(("log", "Reanudado.", "hito"))
        else:
            self.pausado.set()
            self.btn_pausa.configure(text="Reanudar")
            self.cola.put(("log", "Pausado. Lo enviado ya quedó registrado.", "hito"))

    def _detener(self):
        if not self.en_marcha:
            return
        if messagebox.askyesno("Detener envío",
                               "¿Detener el envío?\n\nLo ya enviado queda guardado y "
                               "puedes retomarlo más tarde."):
            self.detener.set()
            self.pausado.clear()
            self.cola.put(("log", "Deteniendo…", "hito"))

    # ── Hilo de trabajo ─────────────────────────────────────────────────────
    def _trabajo(self, destinatarios):
        pausa_seg = 6.0
        for i, (email, nombre, creditos, premium) in enumerate(destinatarios, 1):
            if self.detener.is_set():
                self.cola.put(("log", "Envío detenido por el usuario.", "hito"))
                break
            while self.pausado.is_set() and not self.detener.is_set():
                time.sleep(0.3)

            asunto, _, html = construir_correo(nombre, creditos, premium)
            try:
                asyncio.run(asyncio.to_thread(_send_email_sync,
                                              construir_msg(email, asunto, html)))
                registrar(email, "ok")
                self.enviados += 1
                self.ultimo_email = email
                self.cola.put(("ok", f"[{i}/{len(destinatarios)}] {email}"))
            except Exception as e:
                registrar(email, "error", str(e)[:500])
                self.fallidos += 1
                self.ultimo_email = email
                self.cola.put(("err", f"[{i}/{len(destinatarios)}] {email} — {type(e).__name__}"))

            if i < len(destinatarios):
                # La pausa se corta en trozos para responder rápido a Detener
                restante = pausa_seg
                while restante > 0 and not self.detener.is_set():
                    time.sleep(min(0.3, restante))
                    restante -= 0.3

        self.cola.put(("fin", None, None))

    # ── Bucle de la ventana ─────────────────────────────────────────────────
    def _procesar_cola(self):
        try:
            while True:
                tipo, dato, *extra = self.cola.get_nowait()
                if tipo == "ok":
                    self._escribir(dato, "ok")
                    self._refrescar_metricas()
                elif tipo == "err":
                    self._escribir(dato, "err")
                    self._refrescar_metricas()
                elif tipo == "log":
                    self._escribir(dato, extra[0] if extra else "info")
                elif tipo == "fin":
                    self._finalizar()
        except queue.Empty:
            pass
        self.after(120, self._procesar_cola)

    def _finalizar(self):
        self.en_marcha = False
        self.btn_iniciar.configure(state="normal")
        self.btn_pausa.configure(state="disabled", text="Pausar")
        self.btn_detener.configure(state="disabled")
        self._refrescar_metricas()
        total_txt = formato_duracion(time.time() - self.inicio) if self.inicio else "—"
        self._escribir(f"══ Terminado: {self.enviados} enviados, "
                       f"{self.fallidos} fallidos en {total_txt} ══", "hito")


def main():
    listo, medio = transporte_listo()
    if not listo:
        print(f"ERROR: no hay transporte de correo configurado ({medio})")
        sys.exit(1)
    print(f"[CORREO] Enviando con: {medio}")
    app = VentanaCampana()
    app.mainloop()


if __name__ == "__main__":
    main()
