import hashlib
import io
import os
import time
from datetime import datetime

import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text

# ReportLab para la generación de Comprobantes, Listas y Estados de Cuenta en PDF
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

# ==========================================
# 1. CONFIGURACIÓN DE PÁGINA
# ==========================================
st.set_page_config(
    page_title="Caja de Ahorro Comunitario", page_icon="💰", layout="wide"
)


# ==========================================
# 2. GESTIÓN DE BASE DE DATOS (Supabase / PostgreSQL)
# ==========================================
@st.cache_resource
def obtener_motor():
    db_url = st.secrets["postgres"]["url"]
    return create_engine(
        db_url,
        pool_pre_ping=True,
        pool_recycle=300,
        connect_args={"connect_timeout": 10},
    )


motor = obtener_motor()


def hash_password(password: str, salt: bytes = None) -> str:
    if salt is None:
        salt = os.urandom(16)
    elif isinstance(salt, str):
        salt = bytes.fromhex(salt)
    pwd_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, 100000
    )
    return f"{salt.hex()}:{pwd_hash.hex()}"


def verificar_contrasena(contrasena_ingresada: str, hash_almacenado: str) -> bool:
    try:
        salt_hex, _ = hash_almacenado.split(":")
        salt = bytes.fromhex(salt_hex)
        hash_nuevo = hash_password(contrasena_ingresada, salt)
        return hash_nuevo == hash_almacenado
    except Exception:
        return False


def init_db():
    max_intentos = 3
    intentos = 0
    while intentos < max_intentos:
        try:
            with motor.begin() as conn:
                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS configuracion (
                        clave VARCHAR(50) PRIMARY KEY,
                        valor VARCHAR(550) NOT NULL
                    );
                """)
                )

                res = conn.execute(
                    text("SELECT valor FROM configuracion WHERE clave = 'admin_password'")
                ).fetchone()
                if not res:
                    pass_default_hash = hash_password("admin123")
                    conn.execute(
                        text(
                            "INSERT INTO configuracion (clave, valor) VALUES"
                            " ('admin_password', :val)"
                        ),
                        {"val": pass_default_hash},
                    )

                # TABLAS COMUNITARIAS
                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS socios (
                        id SERIAL PRIMARY KEY,
                        nombre VARCHAR(255) NOT NULL,
                        telefono VARCHAR(50),
                        fecha_registro DATE NOT NULL,
                        estado VARCHAR(20) DEFAULT 'Activo'
                    );
                """)
                )

                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS ahorros (
                        id SERIAL PRIMARY KEY,
                        socio_id INTEGER NOT NULL REFERENCES socios(id),
                        monto NUMERIC(12, 2) NOT NULL,
                        fecha DATE NOT NULL,
                        nota TEXT,
                        anio INTEGER DEFAULT EXTRACT(YEAR FROM CURRENT_DATE)
                    );
                """)
                )

                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS prestamos (
                        id SERIAL PRIMARY KEY,
                        socio_id INTEGER NOT NULL REFERENCES socios(id),
                        monto_prestado NUMERIC(12, 2) NOT NULL,
                        tasa_interes NUMERIC(5, 2) NOT NULL,
                        plazo_meses INTEGER NOT NULL,
                        interes_total NUMERIC(12, 2) NOT NULL,
                        monto_total NUMERIC(12, 2) NOT NULL,
                        fecha_inicio DATE NOT NULL,
                        estado VARCHAR(20) DEFAULT 'Activo',
                        anio INTEGER DEFAULT EXTRACT(YEAR FROM CURRENT_DATE)
                    );
                """)
                )

                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS pagos (
                        id SERIAL PRIMARY KEY,
                        prestamo_id INTEGER NOT NULL REFERENCES prestamos(id),
                        monto_pagado NUMERIC(12, 2) NOT NULL,
                        monto_capital NUMERIC(12, 2) DEFAULT 0.00,
                        monto_interes NUMERIC(12, 2) DEFAULT 0.00,
                        fecha DATE NOT NULL,
                        tipo VARCHAR(20)
                    );
                """)
                )

                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS egresos (
                        id SERIAL PRIMARY KEY,
                        concepto VARCHAR(255) NOT NULL,
                        monto NUMERIC(12, 2) NOT NULL,
                        fecha DATE NOT NULL,
                        responsable VARCHAR(100)
                    );
                """)
                )

                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS cierres_anuales (
                        id SERIAL PRIMARY KEY,
                        anio INTEGER NOT NULL,
                        total_ahorrado NUMERIC(12, 2) NOT NULL,
                        total_intereses NUMERIC(12, 2) NOT NULL,
                        fecha_cierre TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                """)
                )

                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS bitacora (
                        id SERIAL PRIMARY KEY,
                        fecha TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        usuario VARCHAR(100) DEFAULT 'Administrador',
                        accion TEXT NOT NULL
                    );
                """)
                )

                # TABLAS PERSONALES INDEPENDIENTES
                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS personal_socios (
                        id SERIAL PRIMARY KEY,
                        nombre VARCHAR(255) NOT NULL,
                        telefono VARCHAR(50),
                        fecha_registro DATE NOT NULL,
                        estado VARCHAR(20) DEFAULT 'Activo'
                    );
                """)
                )

                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS personal_ahorros (
                        id SERIAL PRIMARY KEY,
                        socio_id INTEGER NOT NULL REFERENCES personal_socios(id),
                        monto NUMERIC(12, 2) NOT NULL,
                        fecha DATE NOT NULL,
                        nota TEXT,
                        tipo_ingreso VARCHAR(100) DEFAULT 'Negocio'
                    );
                """)
                )
                conn.execute(
                    text("""
                    ALTER TABLE IF EXISTS public.personal_ahorros
                    ADD COLUMN IF NOT EXISTS tipo_ingreso VARCHAR(100) DEFAULT 'Negocio';
                """)
                )

                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS personal_prestamos (
                        id SERIAL PRIMARY KEY,
                        socio_id INTEGER NOT NULL REFERENCES personal_socios(id),
                        monto_prestado NUMERIC(12, 2) NOT NULL,
                        tasa_interes NUMERIC(5, 2) NOT NULL,
                        plazo_meses INTEGER NOT NULL,
                        interes_total NUMERIC(12, 2) NOT NULL,
                        monto_total NUMERIC(12, 2) NOT NULL,
                        fecha_inicio DATE NOT NULL,
                        estado VARCHAR(20) DEFAULT 'Activo'
                    );
                """)
                )

                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS personal_pagos (
                        id SERIAL PRIMARY KEY,
                        prestamo_id INTEGER NOT NULL REFERENCES personal_prestamos(id),
                        monto_pagado NUMERIC(12, 2) NOT NULL,
                        monto_capital NUMERIC(12, 2) DEFAULT 0.00,
                        monto_interes NUMERIC(12, 2) DEFAULT 0.00,
                        fecha DATE NOT NULL,
                        tipo VARCHAR(20)
                    );
                """)
                )

                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS personal_egresos (
                        id SERIAL PRIMARY KEY,
                        concepto VARCHAR(255) NOT NULL,
                        monto NUMERIC(12, 2) NOT NULL,
                        fecha DATE NOT NULL,
                        responsable VARCHAR(100)
                    );
                """)
                )

                conn.execute(
                    text("""
                    CREATE TABLE IF NOT EXISTS personal_presupuestos (
                        id SERIAL PRIMARY KEY,
                        mes INTEGER NOT NULL,
                        anio INTEGER NOT NULL,
                        categoria VARCHAR(150) NOT NULL,
                        monto_presupuestado NUMERIC(12, 2) NOT NULL,
                        UNIQUE (mes, anio, categoria)
                    );
                """)
                )

                # Habilitar Row Level Security (RLS) en tablas públicas para proteger vía Data API
                tablas_rls = [
                    "configuracion",
                    "socios",
                    "ahorros",
                    "prestamos",
                    "pagos",
                    "egresos",
                    "cierres_anuales",
                    "bitacora",
                    "personal_socios",
                    "personal_ahorros",
                    "personal_prestamos",
                    "personal_pagos",
                    "personal_egresos",
                    "personal_presupuestos",
                ]
                for tabla in tablas_rls:
                    conn.execute(
                        text(
                            f"ALTER TABLE IF EXISTS public.{tabla} ENABLE ROW LEVEL SECURITY;"
                        )
                    )
            break
        except Exception as e:
            intentos += 1
            if intentos >= max_intentos:
                st.error(
                    f"❌ Error crítico de conexión a la base de datos tras {max_intentos} intentos: {e}"
                )
                st.stop()
            else:
                time.sleep(2)


if "db_inicializada" not in st.session_state:
    init_db()
    st.session_state.db_inicializada = True


# ==========================================
# 3. FUNCIONES UTILITARIAS Y GENERACIÓN PDF
# ==========================================
def obtener_hash_password_bd():
    with motor.connect() as conn:
        res = conn.execute(
            text("SELECT valor FROM configuracion WHERE clave = 'admin_password'")
        ).fetchone()
        return res[0] if res else None


def registrar_bitacora(accion: str):
    try:
        with motor.begin() as conn:
            conn.execute(
                text("INSERT INTO bitacora (accion) VALUES (:accion)"),
                {"accion": accion},
            )
    except Exception as e:
        st.error(f"Error al registrar en bitácora: {e}")


def to_excel(df: pd.DataFrame) -> bytes:
    salida = io.BytesIO()
    try:
        with pd.ExcelWriter(salida, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="Reporte")
        salida.seek(0)
    except ModuleNotFoundError:
        st.error("Error: La librería 'openpyxl' no está instalada.")
        return b""
    return salida.getvalue()


def leer_hoja_excel(archivo_subido, nombre_hoja=0, fila_encabezado=0) -> pd.DataFrame:
    nombre_archivo = archivo_subido.name.lower()
    engine = "pyxlsb" if nombre_archivo.endswith(".xlsb") else None
    df = pd.read_excel(
        archivo_subido,
        sheet_name=nombre_hoja,
        header=fila_encabezado,
        engine=engine,
    )
    df.columns = [
        " ".join(str(c).replace("\n", " ").split()).strip()
        for c in df.columns
    ]
    return df


def limpiar_monto(valor) -> float:
    if pd.isna(valor):
        return 0.0
    txt = str(valor).replace("C$", "").replace("$", "").replace(",", "").strip()
    if txt == "" or txt.lower() in ("nan", "none", "-"):
        return 0.0
    return float(txt)


def generar_comprobante_generico_pdf(
    titulo_doc: str,
    subtitulo: str,
    comprobante_id: str,
    fecha: str,
    persona: str,
    detalles_dict: dict,
) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=40,
        leftMargin=40,
        topMargin=40,
        bottomMargin=40,
    )
    styles = getSampleStyleSheet()

    style_header = ParagraphStyle(
        "HeaderStyle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=18,
        leading=22,
        textColor=colors.HexColor("#1A365D"),
        alignment=1,
    )
    style_sub = ParagraphStyle(
        "SubStyle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=11,
        leading=14,
        textColor=colors.HexColor("#4A5568"),
        alignment=1,
    )
    style_title = ParagraphStyle(
        "TitleStyle",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=14,
        leading=18,
        textColor=colors.HexColor("#2B6CB0"),
        alignment=1,
    )
    style_body = ParagraphStyle(
        "BodyStyle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        leading=14,
        textColor=colors.HexColor("#2D3748"),
    )
    style_bold = ParagraphStyle("BoldStyle", parent=style_body, fontName="Helvetica-Bold")

    story = []
    story.append(Paragraph(f"<b>{titulo_doc}</b>", style_header))
    story.append(Paragraph(subtitulo, style_sub))
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#2B6CB0")))
    story.append(Spacer(1, 15))
    story.append(Paragraph(f"<b>{comprobante_id}</b>", style_title))
    story.append(Spacer(1, 10))

    datos_tabla = [
        [Paragraph("<b>Fecha:</b>", style_bold), Paragraph(str(fecha), style_body)],
        [Paragraph("<b>Cliente / Titular:</b>", style_bold), Paragraph(str(persona), style_body)],
    ]
    t_info = Table(datos_tabla, colWidths=[150, 350])
    t_info.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(t_info)
    story.append(Spacer(1, 15))

    desglose_tabla = [
        [
            Paragraph("<b>Concepto / Parámetro</b>", style_bold),
            Paragraph("<b>Detalle / Valor</b>", style_bold),
        ]
    ]
    for k, v in detalles_dict.items():
        desglose_tabla.append(
            [
                Paragraph(str(k), style_body),
                Paragraph(str(v), style_bold if "C$" in str(v) else style_body),
            ]
        )

    t_desglose = Table(desglose_tabla, colWidths=[280, 220])
    t_desglose.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1A202C")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E0")),
                ("PADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(t_desglose)
    story.append(Spacer(1, 50))

    firmas_tabla = [
        [
            Paragraph("_______________________________", style_sub),
            Paragraph("_______________________________", style_sub),
        ],
        [
            Paragraph("<b>Firma Cliente</b>", style_sub),
            Paragraph("<b>Firma Autorizada</b>", style_sub),
        ],
    ]
    t_firmas = Table(firmas_tabla, colWidths=[250, 250])
    t_firmas.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 1), (-1, 1), 4),
            ]
        )
    )
    story.append(t_firmas)

    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()


def generar_estado_cuenta_pdf(
    cliente: str, df_ahorros: pd.DataFrame, df_prestamos: pd.DataFrame
) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=40,
        leftMargin=40,
        topMargin=40,
        bottomMargin=40,
    )
    styles = getSampleStyleSheet()

    style_header = ParagraphStyle(
        "HeaderStyle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=18,
        textColor=colors.HexColor("#1A365D"),
        alignment=1,
    )
    style_sub = ParagraphStyle(
        "SubStyle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=11,
        textColor=colors.HexColor("#4A5568"),
        alignment=1,
    )
    style_sec = ParagraphStyle(
        "SecStyle",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=13,
        textColor=colors.HexColor("#2B6CB0"),
    )
    style_body = ParagraphStyle(
        "BodyStyle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        textColor=colors.HexColor("#2D3748"),
    )
    style_bold = ParagraphStyle("BoldStyle", parent=style_body, fontName="Helvetica-Bold")

    story = []
    story.append(Paragraph("<b>ESTADO DE CUENTA</b>", style_header))
    story.append(
        Paragraph(
            f"Titular: <b>{cliente}</b> | Fecha de emisión: {datetime.now().strftime('%Y-%m-%d')}",
            style_sub,
        )
    )
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#2B6CB0")))
    story.append(Spacer(1, 15))

    tot_ah = float(df_ahorros["monto"].sum()) if not df_ahorros.empty else 0.0
    tot_pr = float(df_prestamos["monto_total"].sum()) if not df_prestamos.empty else 0.0
    story.append(
        Paragraph(
            f"<b>Total Ahorrado:</b> C$ {tot_ah:,.2f} &nbsp;&nbsp;|&nbsp;&nbsp; <b>Total Préstamos (con intereses):</b> C$ {tot_pr:,.2f}",
            style_body,
        )
    )
    story.append(Spacer(1, 12))

    story.append(Paragraph("<b>Resumen de Ahorros</b>", style_sec))
    story.append(Spacer(1, 5))
    if not df_ahorros.empty:
        tiene_tipo = "tipo_ingreso" in df_ahorros.columns
        if tiene_tipo:
            t_ah_data = [
                [
                    Paragraph("<b>Fecha</b>", style_bold),
                    Paragraph("<b>Tipo de Ingreso</b>", style_bold),
                    Paragraph("<b>Monto (C$)</b>", style_bold),
                    Paragraph("<b>Nota</b>", style_bold),
                ]
            ]
            for _, r in df_ahorros.iterrows():
                t_ah_data.append(
                    [
                        Paragraph(str(r["fecha"]), style_body),
                        Paragraph(str(r["tipo_ingreso"] or "Negocio"), style_body),
                        Paragraph(f"C$ {float(r['monto']):,.2f}", style_body),
                        Paragraph(str(r["nota"] or "-"), style_body),
                    ]
                )
            t_ah = Table(t_ah_data, colWidths=[85, 125, 110, 180])
        else:
            t_ah_data = [
                [
                    Paragraph("<b>Fecha</b>", style_bold),
                    Paragraph("<b>Monto (C$)</b>", style_bold),
                    Paragraph("<b>Nota</b>", style_bold),
                ]
            ]
            for _, r in df_ahorros.iterrows():
                t_ah_data.append(
                    [
                        Paragraph(str(r["fecha"]), style_body),
                        Paragraph(f"C$ {float(r['monto']):,.2f}", style_body),
                        Paragraph(str(r["nota"] or "-"), style_body),
                    ]
                )
            t_ah = Table(t_ah_data, colWidths=[100, 150, 250])

        t_ah.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EDF2F7")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E0")),
                    ("PADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(t_ah)
    else:
        story.append(Paragraph("Sin ahorros registrados.", style_body))

    story.append(Spacer(1, 15))

    story.append(Paragraph("<b>Resumen de Préstamos</b>", style_sec))
    story.append(Spacer(1, 5))
    if not df_prestamos.empty:
        t_pr_data = [
            [
                Paragraph("<b>ID</b>", style_bold),
                Paragraph("<b>Monto Prestado</b>", style_bold),
                Paragraph("<b>Tasa</b>", style_bold),
                Paragraph("<b>Total</b>", style_bold),
                Paragraph("<b>Estado</b>", style_bold),
            ]
        ]
        for _, r in df_prestamos.iterrows():
            t_pr_data.append(
                [
                    Paragraph(str(r["id"]), style_body),
                    Paragraph(f"C$ {float(r['monto_prestado']):,.2f}", style_body),
                    Paragraph(f"{r['tasa_interes']}%", style_body),
                    Paragraph(f"C$ {float(r['monto_total']):,.2f}", style_body),
                    Paragraph(str(r["estado"]), style_body),
                ]
            )
        t_pr = Table(t_pr_data, colWidths=[40, 120, 80, 140, 120])
        t_pr.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EDF2F7")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E0")),
                    ("PADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(t_pr)
    else:
        story.append(Paragraph("Sin préstamos registrados.", style_body))

    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()


def generar_lista_pdf(
    titulo: str, subtitulo: str, columnas: list, filas: list, resumen_texto: str = ""
) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=35,
        leftMargin=35,
        topMargin=35,
        bottomMargin=35,
    )
    styles = getSampleStyleSheet()

    style_header = ParagraphStyle(
        "ListHeader",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=20,
        textColor=colors.HexColor("#1A365D"),
        alignment=1,
    )
    style_sub = ParagraphStyle(
        "ListSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        leading=13,
        textColor=colors.HexColor("#4A5568"),
        alignment=1,
    )
    style_body = ParagraphStyle(
        "ListBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#2D3748"),
    )
    style_bold = ParagraphStyle("ListBold", parent=style_body, fontName="Helvetica-Bold")

    story = []
    story.append(Paragraph(f"<b>{titulo}</b>", style_header))
    story.append(
        Paragraph(
            f"{subtitulo} | Generado: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            style_sub,
        )
    )
    story.append(Spacer(1, 8))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#2B6CB0")))
    story.append(Spacer(1, 12))

    if resumen_texto:
        story.append(Paragraph(f"<b>{resumen_texto}</b>", style_bold))
        story.append(Spacer(1, 10))

    tabla_data = [[Paragraph(f"<b>{col}</b>", style_bold) for col in columnas]]
    for fila in filas:
        tabla_data.append([Paragraph(str(val), style_body) for val in fila])

    num_cols = len(columnas)
    ancho_util = 540
    col_widths = [ancho_util / num_cols] * num_cols

    t = Table(tabla_data, colWidths=col_widths, repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1A202C")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E0")),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F7FAFC")],
                ),
                ("PADDING", (0, 0), (-1, -1), 5),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(t)

    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()


def exportar_consolidado_excel(anio_filtro: int = None) -> bytes:
    salida = io.BytesIO()
    with motor.connect() as conn:
        if anio_filtro:
            df_s = pd.read_sql(text("SELECT * FROM socios"), conn)
            df_a = pd.read_sql(
                text("SELECT * FROM ahorros WHERE EXTRACT(YEAR FROM fecha) = :a"),
                conn,
                params={"a": anio_filtro},
            )
            df_p = pd.read_sql(
                text("SELECT * FROM prestamos WHERE EXTRACT(YEAR FROM fecha_inicio) = :a"),
                conn,
                params={"a": anio_filtro},
            )
            df_pg = pd.read_sql(
                text("SELECT * FROM pagos WHERE EXTRACT(YEAR FROM fecha) = :a"),
                conn,
                params={"a": anio_filtro},
            )
            df_e = pd.read_sql(
                text("SELECT * FROM egresos WHERE EXTRACT(YEAR FROM fecha) = :a"),
                conn,
                params={"a": anio_filtro},
            )
        else:
            df_s = pd.read_sql(text("SELECT * FROM socios"), conn)
            df_a = pd.read_sql(text("SELECT * FROM ahorros"), conn)
            df_p = pd.read_sql(text("SELECT * FROM prestamos"), conn)
            df_pg = pd.read_sql(text("SELECT * FROM pagos"), conn)
            df_e = pd.read_sql(text("SELECT * FROM egresos"), conn)

        with pd.ExcelWriter(salida, engine="openpyxl") as writer:
            df_s.to_excel(writer, index=False, sheet_name="Socios")
            df_a.to_excel(writer, index=False, sheet_name="Ahorros")
            df_p.to_excel(writer, index=False, sheet_name="Prestamos")
            df_pg.to_excel(writer, index=False, sheet_name="Pagos")
            df_e.to_excel(writer, index=False, sheet_name="Egresos")
        salida.seek(0)
    return salida.getvalue()


# ==========================================
# 4. AUTENTICACIÓN / CONTROL DE ACCESO
# ==========================================
if "autenticado" not in st.session_state:
    st.session_state.autenticado = False

st.sidebar.title("🔐 Control de Acceso")

if not st.session_state.autenticado:
    password_input = st.sidebar.text_input("Contraseña de Administrador", type="password")
    if st.sidebar.button("Iniciar sesión"):
        hash_almacenado = obtener_hash_password_bd()
        if hash_almacenado and verificar_contrasena(password_input, hash_almacenado):
            st.session_state.autenticado = True
            registrar_bitacora("Inicio de sesión exitosa como Administrador.")
            st.sidebar.success("¡Acceso concedido!")
            st.rerun()
        else:
            st.sidebar.error("Contraseña incorrecta.")
    st.warning(
        "⚠️ Debes iniciar sesión como Administrador en la barra lateral para acceder al sistema."
    )
    st.stop()
else:
    st.sidebar.success("Sesión activa como Administrador")
    with st.sidebar.expander("🔑 Cambiar Contraseña"):
        pwd_actual = st.text_input("Contraseña Actual", type="password", key="pwd_act")
        pwd_nueva = st.text_input("Nueva Contraseña", type="password", key="pwd_nuev")
        if st.button("Actualizar Clave"):
            hash_almacenado = obtener_hash_password_bd()
            if hash_almacenado and verificar_contrasena(pwd_actual, hash_almacenado):
                if len(pwd_nueva.strip()) >= 4:
                    nuevo_hash = hash_password(pwd_nueva.strip())
                    with motor.begin() as conn:
                        conn.execute(
                            text(
                                "UPDATE configuracion SET valor = :v WHERE clave = 'admin_password'"
                            ),
                            {"v": nuevo_hash},
                        )
                    registrar_bitacora("Cambio de contraseña de administrador.")
                    st.success("Contraseña actualizada e encriptada correctamente.")
                else:
                    st.error("La nueva contraseña debe tener al menos 4 caracteres.")
            else:
                st.error("La contraseña actual es incorrecta.")

    if st.sidebar.button("Cerrar sesión"):
        st.session_state.autenticado = False
        st.rerun()

# ==========================================
# 5. MENÚ NAVEGACIÓN LATERAL
# ==========================================
st.sidebar.markdown("---")
st.sidebar.title("🏦 Menú Principal")
opcion = st.sidebar.radio(
    "Selecciona una sección:",
    [
        "📊 Panel General",
        "👥 Socios",
        "💵 Ahorros y Cuotas",
        "🤝 Préstamos",
        "🧮 Simulador de Préstamos",
        "📖 Pagos de Préstamos",
        "💸 Egresos y Gastos",
        "📜 Estado de Cuenta",
        "🎉 Liquidación Anual",
        "📅 Cierre Mensual y Anual",
        "🛡️ Bitácora de Auditoría",
        "📂 Mis Proyectos Personales",
    ],
)

# ==========================================
# SECCIÓN 1: PANEL GENERAL (COMUNITARIO)
# ==========================================
if opcion == "📊 Panel General":
    st.title("📊 Panel General de la Caja de Ahorro")
    st.caption("Resumen financiero consolidado en Córdoba (C$).")

    with motor.connect() as conn:
        df_ahorros = pd.read_sql(
            text("SELECT COALESCE(SUM(monto), 0) as total FROM ahorros"), conn
        )
        total_ahorrado = float(df_ahorros["total"].iloc[0])

        df_prestamos = pd.read_sql(
            text(
                "SELECT COALESCE(SUM(monto_prestado), 0) as total FROM prestamos WHERE estado = 'Activo'"
            ),
            conn,
        )
        total_prestado = float(df_prestamos["total"].iloc[0])

        df_pagos = pd.read_sql(
            text("SELECT COALESCE(SUM(monto_pagado), 0) as total FROM pagos"), conn
        )
        total_recaudado = float(df_pagos["total"].iloc[0])

        df_egresos = pd.read_sql(
            text("SELECT COALESCE(SUM(monto), 0) as total FROM egresos"), conn
        )
        total_egresos = float(df_egresos["total"].iloc[0])

        df_socios = pd.read_sql(
            text("SELECT COUNT(*) as total FROM socios WHERE estado = 'Activo'"), conn
        )
        total_socios = int(df_socios["total"].iloc[0])

        query_mora = """
            SELECT p.id, s.nombre, p.monto_prestado, p.fecha_inicio, p.plazo_meses
            FROM prestamos p
            JOIN socios s ON p.socio_id = s.id
            WHERE p.estado = 'Activo'
            AND (p.fecha_inicio + MAKE_INTERVAL(months => p.plazo_meses)) < CURRENT_DATE
            """
        df_mora = pd.read_sql(text(query_mora), conn)

        consulta_por_vencer = """
            SELECT p.id, s.nombre, p.monto_prestado, p.fecha_inicio,
            (p.fecha_inicio + MAKE_INTERVAL(months => p.plazo_meses)) as fecha_vencimiento
            FROM prestamos p
            JOIN socios s ON p.socio_id = s.id
            WHERE p.estado = 'Activo'
            AND (p.fecha_inicio + MAKE_INTERVAL(months => p.plazo_meses)) >= CURRENT_DATE
            AND (p.fecha_inicio + MAKE_INTERVAL(months => p.plazo_meses)) <= (CURRENT_DATE + INTERVAL '30 days')
            """
        df_por_vencer = pd.read_sql(text(consulta_por_vencer), conn)

        df_mora_sum = pd.read_sql(
            text(
                "SELECT COALESCE(SUM(monto_prestado), 0) as total FROM prestamos WHERE estado = 'Activo' AND (fecha_inicio + MAKE_INTERVAL(months => plazo_meses)) < CURRENT_DATE"
            ),
            conn,
        )
        capital_mora = float(df_mora_sum["total"].iloc[0])
        ratio_mora = (capital_mora / total_prestado * 100) if total_prestado > 0 else 0.0

        fondo_caja = total_ahorrado + total_recaudado - total_prestado - total_egresos

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("💰 Fondo Total Ahorrado", f"C$ {total_ahorrado:,.2f}")
    col2.metric("📉 Capital Prestado Activo", f"C$ {total_prestado:,.2f}")
    col3.metric("📥 Cobros/Abonos Totales", f"C$ {total_recaudado:,.2f}")
    col4.metric("💸 Egresos / Gastos", f"C$ {total_egresos:,.2f}")
    col5.metric("🏦 Disponible en Caja", f"C$ {fondo_caja:,.2f}")

    col_a1, col_a2 = st.columns(2)
    with col_a1:
        if not df_mora.empty:
            st.error(
                f"⚠️ **Atención:** Se identificaron **{len(df_mora)} préstamo(s) en MORA** (Índice de Mora: **{ratio_mora:.1f}%**)."
            )
            with st.expander("👁️ Ver Préstamos en Mora"):
                st.dataframe(df_mora, use_container_width=True)
        else:
            st.success("✅ **Sin morosidad:** Cartera de préstamos al día.")

    with col_a2:
        if not df_por_vencer.empty:
            st.warning(
                f"🔔 **Alerta Temprana:** **{len(df_por_vencer)} préstamo(s)** vencerán en los próximos 30 días."
            )
            with st.expander("👁️ Ver Préstamos Próximos a Vencer"):
                st.dataframe(df_por_vencer, use_container_width=True)
        else:
            st.info("ℹ️ No hay préstamos por vencer en los próximos 30 días.")

    st.markdown("---")
    col_dl1, col_dl2 = st.columns([3, 1])
    with col_dl1:
        st.subheader("📊 Métricas Rápidas")
        st.info(f"👥 **Socios Activos:** {total_socios} socios registrados.")
    with col_dl2:
        anio_exp = st.selectbox(
            "Seleccionar año para filtro (Opcional):",
            ["Todos"] + list(range(2020, 2101)),
            index=0,
        )
        anio_val = None if anio_exp == "Todos" else int(anio_exp)
        st.download_button(
            label="📦 Exportar Copia Completa (Excel)",
            data=exportar_consolidado_excel(anio_val),
            file_name=f"caja_ahorro_respaldo_{datetime.now().strftime('%Y%m%d')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

# ==========================================
# SECCIÓN 2: GESTIÓN DE SOCIOS
# ==========================================
elif opcion == "👥 Socios":
    st.title("👥 Control de Socios")
    tab1, tab2, tab3, tab4 = st.tabs([
        "📋 Listado de Socios",
        "➕ Registrar Nuevo Socio",
        "✏️ Editar / Eliminar Socio",
        "📤 Importar desde Excel",
    ])

    with tab1:
        st.subheader("Socios Registrados")
        with motor.connect() as conn:
            df_socios = pd.read_sql(
                text(
                    'SELECT id as "ID", nombre as "Nombre", telefono as "Teléfono", fecha_registro as "Fecha Registro", estado as "Estado" FROM socios ORDER BY id ASC'
                ),
                conn,
            )
        if not df_socios.empty:
            def crear_link_wa(tel):
                if pd.notna(tel) and str(tel).strip() != "":
                    num_limpio = "".join(filter(str.isdigit, str(tel)))
                    if num_limpio:
                        return f'<a href="https://wa.me/{num_limpio}" target="_blank">💬 Contactar WhatsApp ({tel})</a>'
                return "Sin teléfono"

            df_socios["Acción WhatsApp"] = df_socios["Teléfono"].apply(crear_link_wa)
            st.write(df_socios.to_html(escape=False, index=False), unsafe_allow_html=True)
            st.markdown("<br>", unsafe_allow_html=True)
            st.download_button(
                label="📥 Exportar Socios a Excel",
                data=to_excel(df_socios.drop(columns=["Acción WhatsApp"], errors="ignore")),
                file_name=f"reporte_socios_{datetime.now().strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        else:
            st.info("No hay socios registrados aún.")

    with tab2:
        st.subheader("Formulario de Registro")
        with st.form("form_socio", clear_on_submit=True):
            nombre = st.text_input("Nombre Completo *")
            telefono = st.text_input("Número de Teléfono / WhatsApp")
            fecha_reg = st.date_input("Fecha de Ingreso", datetime.now())
            enviado = st.form_submit_button("Guardar Socio")

        if enviado:
            if nombre.strip() == "":
                st.error("El nombre del socio es obligatorio.")
            else:
                with motor.begin() as conn:
                    conn.execute(
                        text(
                            "INSERT INTO socios (nombre, telefono, fecha_registro) VALUES (:nombre, :telefono, :fecha)"
                        ),
                        {
                            "nombre": nombre,
                            "telefono": telefono,
                            "fecha": str(fecha_reg),
                        },
                    )
                registrar_bitacora(f"Registro de nuevo socio: {nombre}")
                st.success(f"¡Socio '{nombre}' registrado correctamente!")
                st.rerun()

    with tab3:
        st.subheader("Modificar o Eliminar Socio")
        with motor.connect() as conn:
            df_s_edit = pd.read_sql(
                text(
                    "SELECT id, nombre, telefono, fecha_registro, estado FROM socios ORDER BY id DESC"
                ),
                conn,
            )

        if df_s_edit.empty:
            st.info("No hay socios registrados para editar o eliminar.")
        else:
            dict_s_edit = dict(
                zip(
                    [f"ID #{row['id']} - {row['nombre']}" for _, row in df_s_edit.iterrows()],
                    df_s_edit["id"],
                )
            )
            socio_sel = st.selectbox("Selecciona el Socio:", list(dict_s_edit.keys()))
            id_socio_sel = dict_s_edit[socio_sel]
            datos_socio = df_s_edit[df_s_edit["id"] == id_socio_sel].iloc[0]

            with st.form("form_edit_socio"):
                e_nombre = st.text_input("Nombre Completo", value=datos_socio["nombre"])
                e_telefono = st.text_input(
                    "Teléfono / WhatsApp", value=datos_socio["telefono"] or ""
                )
                fecha_orig = pd.to_datetime(datos_socio["fecha_registro"]).date()
                e_fecha = st.date_input("Fecha de Registro", value=fecha_orig)
                e_estado = st.selectbox(
                    "Estado",
                    ["Activo", "Inactivo"],
                    index=0 if datos_socio["estado"] == "Activo" else 1,
                )

                col_b1, col_b2 = st.columns(2)
                with col_b1:
                    btn_guardar_edit = st.form_submit_button("💾 Guardar Cambios")
                with col_b2:
                    btn_eliminar_socio = st.form_submit_button("🗑️ Eliminar Socio")

                if btn_guardar_edit:
                    with motor.begin() as conn:
                        conn.execute(
                            text(
                                "UPDATE socios SET nombre = :nombre, telefono = :telefono, fecha_registro = :fecha, estado = :estado WHERE id = :id"
                            ),
                            {
                                "nombre": e_nombre,
                                "telefono": e_telefono,
                                "fecha": str(e_fecha),
                                "estado": e_estado,
                                "id": id_socio_sel,
                            },
                        )
                    registrar_bitacora(
                        f"Actualización de datos del socio ID {id_socio_sel}: {e_nombre}"
                    )
                    st.success("¡Datos del socio actualizados exitosamente!")
                    st.rerun()

                if btn_eliminar_socio:
                    with motor.begin() as conn:
                        conn.execute(
                            text(
                                "DELETE FROM pagos WHERE prestamo_id IN (SELECT id FROM prestamos WHERE socio_id = :id)"
                            ),
                            {"id": id_socio_sel},
                        )
                        conn.execute(
                            text("DELETE FROM prestamos WHERE socio_id = :id"),
                            {"id": id_socio_sel},
                        )
                        conn.execute(
                            text("DELETE FROM ahorros WHERE socio_id = :id"),
                            {"id": id_socio_sel},
                        )
                        conn.execute(
                            text("DELETE FROM socios WHERE id = :id"),
                            {"id": id_socio_sel},
                        )
                    registrar_bitacora(
                        f"Eliminación de socio ID {id_socio_sel}: {datos_socio['nombre']}"
                    )
                    st.warning(
                        f"Socio ID #{id_socio_sel} y sus registros vinculados han sido eliminados."
                    )
                    st.rerun()

    with tab4:
        st.subheader("📤 Importación / Sincronización de Socios desde Excel")
        st.info(
            "Sube tu archivo Excel (`.xlsx`, `.xls`, `.xlsb`). Cada vez que agregues nuevas filas en Excel y vuelvas a subirlo, "
            "el sistema incorporará únicamente los socios nuevos que aún no estén registrados."
        )

        df_plantilla_s = pd.DataFrame({
            "Nombre": ["MARIA", "DANELIA"],
            "Apellidos": ["MARTINEZ", "RODRIGUEZ"],
            "Telefono": ["88880001", "88880002"],
            "Fecha Ingreso": [
                datetime.now().strftime("%Y-%m-%d"),
                datetime.now().strftime("%Y-%m-%d"),
            ],
        })
        st.download_button(
            label="📥 Descargar Plantilla de Socios (.xlsx)",
            data=to_excel(df_plantilla_s),
            file_name="plantilla_importar_socios.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        archivo_s = st.file_uploader(
            "Seleccionar archivo Excel de Socios",
            type=["xlsx", "xls", "xlsb"],
            key="upload_socios",
        )

        if archivo_s is not None:
            try:
                engine_s = "pyxlsb" if archivo_s.name.lower().endswith(".xlsb") else None
                xl_s = pd.ExcelFile(archivo_s, engine=engine_s)
                hoja_s = st.selectbox("Selecciona la hoja del Excel:", xl_s.sheet_names, key="hoja_s")
                fila_enc_s = st.number_input(
                    "Fila donde están los encabezados (1 = primera fila, 2 = segunda fila):",
                    min_value=1,
                    max_value=20,
                    value=2,
                    step=1,
                    key="enc_s",
                )

                df_raw_s = leer_hoja_excel(
                    archivo_s, nombre_hoja=hoja_s, fila_encabezado=int(fila_enc_s) - 1
                )
                st.write("**Vista previa de datos detectados:**")
                st.dataframe(df_raw_s.head(10), use_container_width=True)

                cols = list(df_raw_s.columns)
                idx_nom = next((i for i, c in enumerate(cols) if "nombre" in c.lower()), 0)
                idx_ape = next((i for i, c in enumerate(cols) if "apellido" in c.lower()), None)
                idx_fec = next((i for i, c in enumerate(cols) if "fecha" in c.lower()), None)
                idx_tel = next(
                    (i for i, c in enumerate(cols) if "tel" in c.lower() or "cel" in c.lower()),
                    None,
                )

                c_map1, c_map2 = st.columns(2)
                with c_map1:
                    col_nombre = st.selectbox("Columna de Nombre *", cols, index=idx_nom)
                    col_apellido = st.selectbox(
                        "Columna de Apellidos (Opcional)",
                        ["(Ninguna)"] + cols,
                        index=(idx_ape + 1) if idx_ape is not None else 0,
                    )
                with c_map2:
                    col_fecha = st.selectbox(
                        "Columna de Fecha de Ingreso",
                        ["(Usar fecha de hoy)"] + cols,
                        index=(idx_fec + 1) if idx_fec is not None else 0,
                    )
                    col_tel = st.selectbox(
                        "Columna de Teléfono (Opcional)",
                        ["(Sin teléfono)"] + cols,
                        index=(idx_tel + 1) if idx_tel is not None else 0,
                    )

                evitar_duplicados = st.checkbox(
                    "Omitir socios que ya existan en la base de datos (por nombre)", value=True
                )
                reiniciar_seq_s = st.checkbox(
                    "Si la tabla de socios está vacía, reiniciar correlativo para que inicie en ID #1",
                    value=True,
                )

                if st.button("🚀 Sincronizar / Importar Socios"):
                    insertados = 0
                    omitidos = 0
                    with motor.begin() as conn:
                        cnt_actual = conn.execute(text("SELECT COUNT(*) FROM socios")).scalar()
                        if cnt_actual == 0 and reiniciar_seq_s:
                            conn.execute(text("ALTER SEQUENCE socios_id_seq RESTART WITH 1;"))

                        existentes = {
                            r[0].strip().upper()
                            for r in conn.execute(text("SELECT nombre FROM socios")).fetchall()
                        }

                        for _, row in df_raw_s.iterrows():
                            nom = str(row[col_nombre]).strip() if pd.notna(row[col_nombre]) else ""
                            if not nom or nom.lower() in ("nan", "none", "total"):
                                continue

                            if col_apellido != "(Ninguna)" and pd.notna(row[col_apellido]):
                                ape = str(row[col_apellido]).strip()
                                if ape.lower() not in ("nan", "none"):
                                    nom = f"{nom} {ape}".strip()

                            if evitar_duplicados and nom.upper() in existentes:
                                omitidos += 1
                                continue

                            if col_fecha != "(Usar fecha de hoy)" and pd.notna(row[col_fecha]):
                                try:
                                    fecha_val = pd.to_datetime(row[col_fecha], dayfirst=True).date()
                                except Exception:
                                    fecha_val = datetime.now().date()
                            else:
                                fecha_val = datetime.now().date()

                            tel_val = ""
                            if col_tel != "(Sin teléfono)" and pd.notna(row[col_tel]):
                                tel_val = str(row[col_tel]).strip()
                                if tel_val.endswith(".0"):
                                    tel_val = tel_val[:-2]

                            conn.execute(
                                text(
                                    "INSERT INTO socios (nombre, telefono, fecha_registro) VALUES (:n, :t, :f)"
                                ),
                                {"n": nom, "t": tel_val, "f": str(fecha_val)},
                            )
                            existentes.add(nom.upper())
                            insertados += 1

                    registrar_bitacora(
                        f"Sincronización desde Excel: {insertados} socios nuevos agregados."
                    )
                    st.success(
                        f"✅ Sincronización completada: **{insertados} socios nuevos** ({omitidos} ya existentes omitidos)."
                    )
                    st.rerun()

            except Exception as e:
                st.error(f"Error al procesar el archivo Excel: {e}")

# ==========================================
# SECCIÓN 3: AHORROS Y CUOTAS
# ==========================================
elif opcion == "💵 Ahorros y Cuotas":
    st.title("💵 Registro de Ahorros")
    with motor.connect() as conn:
        df_socios = pd.read_sql(
            text("SELECT id, nombre FROM socios WHERE estado = 'Activo' ORDER BY nombre ASC"),
            conn,
        )

    if df_socios.empty:
        st.warning("Primero debes registrar socios en la sección '👥 Socios'.")
    else:
        tab1, tab2, tab3, tab4, tab5 = st.tabs([
            "➕ Depositar Ahorro",
            "📜 Historial de Ahorros",
            "✏️ Editar / Corregir Ahorro",
            "📤 Importar Ahorros (Excel)",
            "📋 Lista Automática y PDF",
        ])
        dict_socios = dict(zip(df_socios["nombre"], df_socios["id"]))

        with tab1:
            st.subheader("Registrar Nueva Aportación")
            with st.form("form_ahorro", clear_on_submit=True):
                socio_nom = st.selectbox("Selecciona el Socio *", list(dict_socios.keys()))
                monto_ahorro = st.number_input("Monto Ahorrado (C$) *", min_value=1.0, step=10.0)
                fecha_ahorro = st.date_input("Fecha del Depósito", datetime.now())
                nota_ahorro = st.text_input("Nota / Observación (Opcional)")
                btn_ahorro = st.form_submit_button("Registrar Depósito")

            if btn_ahorro:
                socio_id = dict_socios[socio_nom]
                anio_curr = fecha_ahorro.year
                with motor.begin() as conn:
                    conn.execute(
                        text(
                            "INSERT INTO ahorros (socio_id, monto, fecha, nota, anio) VALUES (:socio_id, :monto, :fecha, :nota, :anio)"
                        ),
                        {
                            "socio_id": socio_id,
                            "monto": monto_ahorro,
                            "fecha": str(fecha_ahorro),
                            "nota": nota_ahorro,
                            "anio": anio_curr,
                        },
                    )
                registrar_bitacora(
                    f"Ahorro de C$ {monto_ahorro:,.2f} registrado para {socio_nom}"
                )
                st.success(f"¡Ahorro de C$ {monto_ahorro:,.2f} registrado para {socio_nom}!")
                st.rerun()

        with tab2:
            st.subheader("Historial de Ahorros")
            with motor.connect() as conn:
                df_ahorros_hist = pd.read_sql(
                    text(
                        "SELECT a.id, s.nombre as socio, a.monto, a.fecha, a.nota FROM ahorros a JOIN socios s ON a.socio_id = s.id ORDER BY a.fecha DESC"
                    ),
                    conn,
                )
            if not df_ahorros_hist.empty:
                st.dataframe(df_ahorros_hist, use_container_width=True)
            else:
                st.info("No hay registros de ahorros.")

        with tab3:
            st.subheader("Editar / Eliminar Ahorro")
            with motor.connect() as conn:
                df_a_edit = pd.read_sql(
                    text(
                        "SELECT a.id, s.nombre as socio, a.monto, a.fecha, a.nota, a.socio_id FROM ahorros a JOIN socios s ON a.socio_id = s.id ORDER BY a.id DESC"
                    ),
                    conn,
                )
            if df_a_edit.empty:
                st.info("No hay depósitos registrados para modificar.")
            else:
                dict_a = {
                    f"ID #{row['id']} - {row['socio']} (C$ {row['monto']:,.2f} - {row['fecha']})": row["id"]
                    for _, row in df_a_edit.iterrows()
                }
                ahorro_sel = st.selectbox("Selecciona Registro:", list(dict_a.keys()))
                id_ahorro_sel = dict_a[ahorro_sel]
                datos_a = df_a_edit[df_a_edit["id"] == id_ahorro_sel].iloc[0]

                with st.form("form_edit_ahorro"):
                    m_monto = st.number_input("Monto (C$)", value=float(datos_a["monto"]), min_value=1.0)
                    m_fecha = st.date_input("Fecha", value=pd.to_datetime(datos_a["fecha"]).date())
                    m_nota = st.text_input("Nota", value=datos_a["nota"] or "")

                    col_ea1, col_ea2 = st.columns(2)
                    with col_ea1:
                        btn_up_a = st.form_submit_button("💾 Guardar Cambios")
                    with col_ea2:
                        btn_del_a = st.form_submit_button("🗑️ Eliminar Registro")

                    if btn_up_a:
                        with motor.begin() as conn:
                            conn.execute(
                                text(
                                    "UPDATE ahorros SET monto = :monto, fecha = :fecha, nota = :nota WHERE id = :id"
                                ),
                                {
                                    "monto": m_monto,
                                    "fecha": str(m_fecha),
                                    "nota": m_nota,
                                    "id": id_ahorro_sel,
                                },
                            )
                        registrar_bitacora(f"Actualización de ahorro ID {id_ahorro_sel}")
                        st.success("¡Registro de ahorro actualizado!")
                        st.rerun()

                    if btn_del_a:
                        with motor.begin() as conn:
                            conn.execute(
                                text("DELETE FROM ahorros WHERE id = :id"),
                                {"id": id_ahorro_sel},
                            )
                        registrar_bitacora(f"Eliminación de ahorro ID {id_ahorro_sel}")
                        st.warning("Registro de ahorro eliminado.")
                        st.rerun()

        with tab4:
            st.subheader("📤 Importación / Sincronización de Ahorros desde Excel")
            st.info(
                "Para tu hoja **Ahorros_Socios**, mantén **Fila donde están los encabezados** en **2**. "
                "Puedes importar todas las columnas de meses (`Mes 1`, `Mes 2`, ...) o seleccionar una columna específica."
            )

            df_plantilla_a = pd.DataFrame({
                "Socio": ["KAYRO LOPEZ", "EUDOSIA LOPEZ"],
                "Monto": [50000.00, 5000.00],
                "Fecha": [
                    datetime.now().strftime("%Y-%m-%d"),
                    datetime.now().strftime("%Y-%m-%d"),
                ],
                "Nota": ["Mes 1", "Mes 1"],
            })
            st.download_button(
                label="📥 Descargar Plantilla de Ahorros (.xlsx)",
                data=to_excel(df_plantilla_a),
                file_name="plantilla_importar_ahorros.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

            archivo_a = st.file_uploader(
                "Seleccionar archivo Excel de Ahorros",
                type=["xlsx", "xls", "xlsb"],
                key="upload_ahorros",
            )

            if archivo_a is not None:
                try:
                    engine_a = "pyxlsb" if archivo_a.name.lower().endswith(".xlsb") else None
                    xl_a = pd.ExcelFile(archivo_a, engine=engine_a)
                    idx_hoja_a = next(
                        (i for i, h in enumerate(xl_a.sheet_names) if "ahorr" in h.lower()), 0
                    )
                    hoja_a = st.selectbox(
                        "Selecciona la hoja de Ahorros:",
                        xl_a.sheet_names,
                        index=idx_hoja_a,
                        key="hoja_a",
                    )
                    fila_enc_a = st.number_input(
                        "Fila donde están los encabezados (usa 2 si la fila 1 es un título):",
                        min_value=1,
                        max_value=20,
                        value=2,
                        step=1,
                        key="enc_a",
                    )

                    df_raw_a = leer_hoja_excel(
                        archivo_a, nombre_hoja=hoja_a, fila_encabezado=int(fila_enc_a) - 1
                    )
                    st.write("**Vista previa de datos detectados:**")
                    st.dataframe(df_raw_a.head(10), use_container_width=True)

                    cols_a = list(df_raw_a.columns)
                    idx_asoc = next(
                        (i for i, c in enumerate(cols_a) if "nombre" in c.lower() or "socio" in c.lower()),
                        0,
                    )
                    idx_aape = next(
                        (i for i, c in enumerate(cols_a) if "apellido" in c.lower()), None
                    )
                    cols_meses = [c for c in cols_a if c.lower().startswith("mes ")]
                    idx_amon = next(
                        (
                            i
                            for i, c in enumerate(cols_a)
                            if "monto" in c.lower() or c.lower().startswith("mes ")
                        ),
                        0,
                    )

                    ca1, ca2 = st.columns(2)
                    with ca1:
                        col_a_socio = st.selectbox("Columna de Nombre / Socio *", cols_a, index=idx_asoc)
                        col_a_apellido = st.selectbox(
                            "Columna de Apellidos (Opcional)",
                            ["(Ninguna)"] + cols_a,
                            index=(idx_aape + 1) if idx_aape is not None else 0,
                        )
                    with ca2:
                        modo_meses = st.checkbox(
                            "Leer todas las columnas de meses (Mes 1, Mes 2, ...)",
                            value=len(cols_meses) > 0,
                        )
                        anio_base_a = st.number_input(
                            "Año para los aportes por columna de mes:",
                            min_value=2020,
                            max_value=2100,
                            value=datetime.now().year,
                            step=1,
                        )
                        if not modo_meses:
                            col_a_monto = st.selectbox(
                                "Columna de Monto Ahorrado *", cols_a, index=idx_amon
                            )
                            fecha_fija_a = st.date_input("Fecha del aporte", datetime.now())

                    evitar_dup_a = st.checkbox(
                        "Omitir aportes idénticos ya registrados (mismo socio, monto y fecha)", value=True
                    )
                    crear_soc_a = st.checkbox("Crear socio automáticamente si no existe", value=True)

                    if st.button("🚀 Sincronizar / Importar Ahorros"):
                        mapa_soc_a = {k.strip().upper(): v for k, v in dict_socios.items()}
                        importados_a = 0
                        omitidos_a = 0
                        no_encontrados_a = []

                        with motor.begin() as conn:
                            existentes_a = {
                                (r[0], round(float(r[1]), 2), str(r[2]))
                                for r in conn.execute(
                                    text("SELECT socio_id, monto, fecha FROM ahorros")
                                ).fetchall()
                            }

                            for _, row in df_raw_a.iterrows():
                                nom_a = (
                                    str(row[col_a_socio]).strip()
                                    if pd.notna(row[col_a_socio])
                                    else ""
                                )
                                if not nom_a or nom_a.lower() in ("nan", "none", "total"):
                                    continue

                                if col_a_apellido != "(Ninguna)" and pd.notna(row[col_a_apellido]):
                                    ape_a = str(row[col_a_apellido]).strip()
                                    if ape_a.lower() not in ("nan", "none"):
                                        nom_a = f"{nom_a} {ape_a}".strip()

                                clave_a = nom_a.upper()
                                sid_a = mapa_soc_a.get(clave_a)

                                if sid_a is None:
                                    if crear_soc_a:
                                        res_s = conn.execute(
                                            text(
                                                "INSERT INTO socios (nombre, fecha_registro) VALUES (:n, :f) RETURNING id"
                                            ),
                                            {"n": nom_a, "f": str(datetime.now().date())},
                                        )
                                        sid_a = res_s.fetchone()[0]
                                        mapa_soc_a[clave_a] = sid_a
                                    else:
                                        no_encontrados_a.append(nom_a)
                                        continue

                                if modo_meses:
                                    for c_mes in cols_meses:
                                        monto_m = limpiar_monto(row[c_mes])
                                        if monto_m <= 0:
                                            continue
                                        try:
                                            num_mes = int("".join(filter(str.isdigit, c_mes)))
                                            mes_val = num_mes if 1 <= num_mes <= 12 else 1
                                        except Exception:
                                            mes_val = 1
                                        fecha_m = datetime(int(anio_base_a), mes_val, 1).date()

                                        if (
                                            evitar_dup_a
                                            and (sid_a, round(monto_m, 2), str(fecha_m))
                                            in existentes_a
                                        ):
                                            omitidos_a += 1
                                            continue

                                        conn.execute(
                                            text(
                                                "INSERT INTO ahorros (socio_id, monto, fecha, nota, anio) VALUES (:s, :m, :f, :n, :a)"
                                            ),
                                            {
                                                "s": sid_a,
                                                "m": monto_m,
                                                "f": str(fecha_m),
                                                "n": c_mes,
                                                "a": int(anio_base_a),
                                            },
                                        )
                                        existentes_a.add((sid_a, round(monto_m, 2), str(fecha_m)))
                                        importados_a += 1
                                else:
                                    monto_a_val = limpiar_monto(row[col_a_monto])
                                    if monto_a_val <= 0:
                                        continue

                                    if (
                                        evitar_dup_a
                                        and (sid_a, round(monto_a_val, 2), str(fecha_fija_a))
                                        in existentes_a
                                    ):
                                        omitidos_a += 1
                                        continue

                                    conn.execute(
                                        text(
                                            "INSERT INTO ahorros (socio_id, monto, fecha, nota, anio) VALUES (:s, :m, :f, :n, :a)"
                                        ),
                                        {
                                            "s": sid_a,
                                            "m": monto_a_val,
                                            "f": str(fecha_fija_a),
                                            "n": "Importado desde Excel",
                                            "a": fecha_fija_a.year,
                                        },
                                    )
                                    existentes_a.add(
                                        (sid_a, round(monto_a_val, 2), str(fecha_fija_a))
                                    )
                                    importados_a += 1

                        registrar_bitacora(
                            f"Sincronización desde Excel: {importados_a} ahorros registrados."
                        )
                        st.success(
                            f"✅ Sincronización completada: **{importados_a} ahorros nuevos** ({omitidos_a} omitidos)."
                        )
                        if no_encontrados_a:
                            st.warning(
                                f"⚠️ Socios no encontrados: {', '.join(set(no_encontrados_a))}"
                            )
                        st.rerun()

                except Exception as e:
                    st.error(f"Error al importar ahorros: {e}")

        with tab5:
            st.subheader("📋 Lista Automática de Ahorros por Socio y PDF")
            col_la1, col_la2 = st.columns(2)
            with col_la1:
                anio_lista_ah = st.selectbox(
                    "Filtrar por Año",
                    ["Todos"] + list(range(2024, 2031)),
                    index=0,
                    key="anio_lista_ah",
                )
            with col_la2:
                tipo_lista_ah = st.radio(
                    "Formato de lista:",
                    ["Consolidado por Socio", "Detalle de Depósitos"],
                    horizontal=True,
                )

            with motor.connect() as conn:
                if anio_lista_ah == "Todos":
                    if tipo_lista_ah == "Consolidado por Socio":
                        df_lista_ah = pd.read_sql(
                            text("""
                            SELECT s.id as "ID Socio", s.nombre as "Socio",
                                   COUNT(a.id) as "Aportes",
                                   COALESCE(SUM(a.monto), 0) as "Total Ahorrado (C$)",
                                   MAX(a.fecha) as "Último Aporte"
                            FROM socios s
                            LEFT JOIN ahorros a ON s.id = a.socio_id
                            GROUP BY s.id, s.nombre
                            ORDER BY s.nombre ASC
                        """),
                            conn,
                        )
                    else:
                        df_lista_ah = pd.read_sql(
                            text("""
                            SELECT a.id as "ID", s.nombre as "Socio", a.monto as "Monto (C$)",
                                   a.fecha as "Fecha", COALESCE(a.nota, '-') as "Nota"
                            FROM ahorros a
                            JOIN socios s ON a.socio_id = s.id
                            ORDER BY a.fecha DESC, a.id DESC
                        """),
                            conn,
                        )
                else:
                    if tipo_lista_ah == "Consolidado por Socio":
                        df_lista_ah = pd.read_sql(
                            text("""
                            SELECT s.id as "ID Socio", s.nombre as "Socio",
                                   COUNT(a.id) as "Aportes",
                                   COALESCE(SUM(a.monto), 0) as "Total Ahorrado (C$)",
                                   MAX(a.fecha) as "Último Aporte"
                            FROM socios s
                            LEFT JOIN ahorros a ON s.id = a.socio_id AND EXTRACT(YEAR FROM a.fecha) = :a
                            GROUP BY s.id, s.nombre
                            ORDER BY s.nombre ASC
                        """),
                            conn,
                            params={"a": int(anio_lista_ah)},
                        )
                    else:
                        df_lista_ah = pd.read_sql(
                            text("""
                            SELECT a.id as "ID", s.nombre as "Socio", a.monto as "Monto (C$)",
                                   a.fecha as "Fecha", COALESCE(a.nota, '-') as "Nota"
                            FROM ahorros a
                            JOIN socios s ON a.socio_id = s.id
                            WHERE EXTRACT(YEAR FROM a.fecha) = :a
                            ORDER BY a.fecha DESC, a.id DESC
                        """),
                            conn,
                            params={"a": int(anio_lista_ah)},
                        )

            if not df_lista_ah.empty:
                st.dataframe(df_lista_ah, use_container_width=True)
                col_tot_ah = (
                    "Total Ahorrado (C$)"
                    if "Total Ahorrado (C$)" in df_lista_ah.columns
                    else "Monto (C$)"
                )
                suma_ah = float(df_lista_ah[col_tot_ah].sum())
                st.metric("💰 Total en Lista", f"C$ {suma_ah:,.2f}")

                filas_pdf_ah = []
                for _, r in df_lista_ah.iterrows():
                    fila_fmt = []
                    for c in df_lista_ah.columns:
                        val = r[c]
                        if "(C$)" in c and pd.notna(val):
                            fila_fmt.append(f"C$ {float(val):,.2f}")
                        else:
                            fila_fmt.append(str(val) if pd.notna(val) else "-")
                    filas_pdf_ah.append(fila_fmt)

                pdf_lista_ah = generar_lista_pdf(
                    titulo="LISTA DE AHORROS Y CUOTAS",
                    subtitulo=f"{tipo_lista_ah} | Año: {anio_lista_ah}",
                    columnas=list(df_lista_ah.columns),
                    filas=filas_pdf_ah,
                    resumen_texto=f"Total Acumulado: C$ {suma_ah:,.2f}",
                )

                c_exp1, c_exp2 = st.columns(2)
                with c_exp1:
                    st.download_button(
                        label="🖨️ Descargar Lista de Ahorros en PDF (Para Imprimir)",
                        data=pdf_lista_ah,
                        file_name=f"lista_ahorros_{anio_lista_ah}.pdf",
                        mime="application/pdf",
                    )
                with c_exp2:
                    st.download_button(
                        label="📥 Descargar Lista en Excel",
                        data=to_excel(df_lista_ah),
                        file_name=f"lista_ahorros_{anio_lista_ah}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
            else:
                st.info("No hay datos de ahorros para mostrar en la lista.")

# ==========================================
# SECCIÓN 4: PRÉSTAMOS COMUNITARIOS
# ==========================================
elif opcion == "🤝 Préstamos":
    st.title("🤝 Gestión de Préstamos Comunitarios")
    with motor.connect() as conn:
        df_socios = pd.read_sql(
            text("SELECT id, nombre FROM socios WHERE estado = 'Activo' ORDER BY nombre ASC"),
            conn,
        )

    if df_socios.empty:
        st.warning("Debe registrar socios activos para otorgar préstamos.")
    else:
        tab1, tab2, tab3, tab4, tab5 = st.tabs([
            "➕ Otorgar Préstamo",
            "📋 Cartera de Préstamos Activos",
            "✏️ Editar / Eliminar Préstamo",
            "📤 Importar Préstamos (Excel)",
            "📋 Lista Automática y PDF",
        ])
        dict_socios = dict(zip(df_socios["nombre"], df_socios["id"]))

        with tab1:
            with st.form("form_prestamo", clear_on_submit=True):
                soc_nom = st.selectbox("Seleccionar Socio *", list(dict_socios.keys()))
                m_prestado = st.number_input("Monto Prestado (C$) *", min_value=100.0, step=100.0)
                t_interes = st.number_input(
                    "Tasa de Interés Mensual (%) *", min_value=0.0, value=5.0, step=0.5
                )
                p_meses = st.number_input("Plazo en Meses *", min_value=1, value=12, step=1)
                f_inicio = st.date_input("Fecha de Inicio", datetime.now())
                btn_p = st.form_submit_button("Aprobar y Registrar Préstamo")

                if btn_p:
                    sid = dict_socios[soc_nom]
                    interes_tot = m_prestado * (t_interes / 100.0) * p_meses
                    monto_tot = m_prestado + interes_tot
                    anio_c = f_inicio.year

                    with motor.begin() as conn:
                        conn.execute(
                            text("""
                            INSERT INTO prestamos (socio_id, monto_prestado, tasa_interes, plazo_meses, interes_total, monto_total, fecha_inicio, anio)
                            VALUES (:s, :mp, :ti, :pl, :it, :mt, :fi, :a)
                        """),
                            {
                                "s": sid,
                                "mp": m_prestado,
                                "ti": t_interes,
                                "pl": p_meses,
                                "it": interes_tot,
                                "mt": monto_tot,
                                "fi": str(f_inicio),
                                "a": anio_c,
                            },
                        )
                    registrar_bitacora(
                        f"Préstamo de C$ {m_prestado:,.2f} otorgado a {soc_nom}"
                    )
                    st.success("¡Préstamo registrado y aprobado con éxito!")
                    st.rerun()

        with tab2:
            with motor.connect() as conn:
                df_p_act = pd.read_sql(
                    text(
                        "SELECT p.id, s.nombre as socio, p.monto_prestado, p.tasa_interes, p.plazo_meses, p.monto_total, p.fecha_inicio, p.estado FROM prestamos p JOIN socios s ON p.socio_id = s.id ORDER BY p.id DESC"
                    ),
                    conn,
                )
            if not df_p_act.empty:
                st.dataframe(df_p_act, use_container_width=True)
            else:
                st.info("No hay préstamos registrados.")

        with tab3:
            st.subheader("Editar o Eliminar Préstamo")
            with motor.connect() as conn:
                df_p_edit = pd.read_sql(
                    text("""
                    SELECT p.id, s.nombre as socio, p.monto_prestado, p.tasa_interes,
                           p.plazo_meses, p.monto_total, p.fecha_inicio, p.estado
                    FROM prestamos p
                    JOIN socios s ON p.socio_id = s.id
                    ORDER BY p.id DESC
                """),
                    conn,
                )

            if df_p_edit.empty:
                st.info("No hay préstamos registrados para editar o eliminar.")
            else:
                dict_p_edit = {
                    f"Préstamo #{row['id']} - {row['socio']} (C$ {float(row['monto_prestado']):,.2f} | {row['fecha_inicio']} | {row['estado']})": row["id"]
                    for _, row in df_p_edit.iterrows()
                }
                pres_edit_sel = st.selectbox("Selecciona el Préstamo:", list(dict_p_edit.keys()))
                id_pres_edit = dict_p_edit[pres_edit_sel]
                datos_p = df_p_edit[df_p_edit["id"] == id_pres_edit].iloc[0]

                with st.form("form_edit_prestamo"):
                    e_mp = st.number_input(
                        "Monto Prestado (C$)",
                        value=float(datos_p["monto_prestado"]),
                        min_value=1.0,
                        step=100.0,
                    )
                    e_ti = st.number_input(
                        "Tasa de Interés Mensual (%)",
                        value=float(datos_p["tasa_interes"]),
                        min_value=0.0,
                        max_value=999.0,
                        step=0.5,
                    )
                    e_pl = st.number_input(
                        "Plazo en Meses", value=int(datos_p["plazo_meses"]), min_value=1, step=1
                    )
                    e_fi = st.date_input(
                        "Fecha de Inicio", value=pd.to_datetime(datos_p["fecha_inicio"]).date()
                    )
                    estados_posibles = ["Activo", "Cancelado", "Inactivo"]
                    idx_est = (
                        estados_posibles.index(datos_p["estado"])
                        if datos_p["estado"] in estados_posibles
                        else 0
                    )
                    e_est = st.selectbox("Estado", estados_posibles, index=idx_est)

                    col_pe1, col_pe2 = st.columns(2)
                    with col_pe1:
                        btn_up_p = st.form_submit_button("💾 Guardar Cambios")
                    with col_pe2:
                        btn_del_p = st.form_submit_button("🗑️ Eliminar Préstamo")

                    if btn_up_p:
                        it_act = e_mp * (e_ti / 100.0) * e_pl
                        mt_act = e_mp + it_act
                        with motor.begin() as conn:
                            conn.execute(
                                text("""
                                UPDATE prestamos
                                SET monto_prestado = :mp, tasa_interes = :ti, plazo_meses = :pl,
                                    interes_total = :it, monto_total = :mt, fecha_inicio = :fi,
                                    estado = :est, anio = :anio
                                WHERE id = :id
                            """),
                                {
                                    "mp": e_mp,
                                    "ti": e_ti,
                                    "pl": e_pl,
                                    "it": it_act,
                                    "mt": mt_act,
                                    "fi": str(e_fi),
                                    "est": e_est,
                                    "anio": e_fi.year,
                                    "id": id_pres_edit,
                                },
                            )
                        registrar_bitacora(
                            f"Actualización de Préstamo #{id_pres_edit} ({datos_p['socio']})"
                        )
                        st.success("¡Préstamo actualizado correctamente!")
                        st.rerun()

                    if btn_del_p:
                        with motor.begin() as conn:
                            conn.execute(
                                text("DELETE FROM pagos WHERE prestamo_id = :id"),
                                {"id": id_pres_edit},
                            )
                            conn.execute(
                                text("DELETE FROM prestamos WHERE id = :id"),
                                {"id": id_pres_edit},
                            )
                        registrar_bitacora(
                            f"Eliminación de Préstamo #{id_pres_edit} ({datos_p['socio']})"
                        )
                        st.warning(f"Préstamo #{id_pres_edit} eliminado.")
                        st.rerun()

        with tab4:
            st.subheader("📤 Importación Masiva de Préstamos desde Excel")
            st.info(
                "Para hojas con título en fila 1 y subtítulo en fila 2, usa **Fila donde están los encabezados = 3**."
            )

            df_plantilla_p = pd.DataFrame({
                "Socio": ["MARIA MARTINEZ", "DANELIA RODRIGUEZ"],
                "Monto Prestado": [5000.00, 3000.00],
                "Tasa Mensual (%)": [5.0, 5.0],
                "Plazo Meses": [6, 4],
                "Fecha Inicio": [
                    datetime.now().strftime("%Y-%m-%d"),
                    datetime.now().strftime("%Y-%m-%d"),
                ],
                "Estado": ["Activo", "Activo"],
            })
            st.download_button(
                label="📥 Descargar Plantilla de Préstamos (.xlsx)",
                data=to_excel(df_plantilla_p),
                file_name="plantilla_importar_prestamos.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

            archivo_p = st.file_uploader(
                "Seleccionar archivo Excel de Préstamos",
                type=["xlsx", "xls", "xlsb"],
                key="upload_prestamos",
            )

            if archivo_p is not None:
                try:
                    engine_p = "pyxlsb" if archivo_p.name.lower().endswith(".xlsb") else None
                    xl_p = pd.ExcelFile(archivo_p, engine=engine_p)
                    idx_hoja_p = next(
                        (i for i, h in enumerate(xl_p.sheet_names) if "prest" in h.lower()), 0
                    )
                    hoja_p = st.selectbox(
                        "Selecciona la hoja de Préstamos:",
                        xl_p.sheet_names,
                        index=idx_hoja_p,
                        key="hoja_p",
                    )
                    fila_enc_p = st.number_input(
                        "Fila donde están los encabezados:",
                        min_value=1,
                        max_value=20,
                        value=3,
                        step=1,
                        key="enc_p",
                    )

                    df_raw_p = leer_hoja_excel(
                        archivo_p, nombre_hoja=hoja_p, fila_encabezado=int(fila_enc_p) - 1
                    )
                    st.write("**Vista previa de datos detectados:**")
                    st.dataframe(df_raw_p.head(10), use_container_width=True)

                    cols_p = list(df_raw_p.columns)
                    idx_psoc = next(
                        (i for i, c in enumerate(cols_p) if "nombre" in c.lower() or "socio" in c.lower()),
                        0,
                    )
                    idx_pape = next(
                        (i for i, c in enumerate(cols_p) if "apellido" in c.lower()), None
                    )
                    idx_pmon = next(
                        (
                            i
                            for i, c in enumerate(cols_p)
                            if "monto prestado" in c.lower()
                            or ("monto" in c.lower() and "prest" in c.lower())
                        ),
                        0,
                    )
                    idx_ptas = next(
                        (i for i, c in enumerate(cols_p) if "tasa" in c.lower() or "%" in c.lower()),
                        None,
                    )
                    idx_ppla = next(
                        (
                            i
                            for i, c in enumerate(cols_p)
                            if "plazo" in c.lower() or "meses" in c.lower()
                        ),
                        None,
                    )
                    idx_pfec = next(
                        (i for i, c in enumerate(cols_p) if "fecha" in c.lower()), None
                    )

                    cp1, cp2 = st.columns(2)
                    with cp1:
                        col_p_socio = st.selectbox("Columna de Socio *", cols_p, index=idx_psoc)
                        col_p_apellido = st.selectbox(
                            "Columna de Apellidos (Opcional)",
                            ["(Ninguna)"] + cols_p,
                            index=(idx_pape + 1) if idx_pape is not None else 0,
                        )
                        col_p_monto = st.selectbox("Columna de Monto Prestado *", cols_p, index=idx_pmon)
                    with cp2:
                        col_p_tasa = st.selectbox(
                            "Columna de Tasa Mensual (%)",
                            ["(Usar tasa fija abajo)"] + cols_p,
                            index=(idx_ptas + 1) if idx_ptas is not None else 0,
                        )
                        tasa_default = st.number_input(
                            "Tasa fija si no hay columna (%)",
                            min_value=0.0,
                            max_value=999.0,
                            value=5.0,
                            step=0.5,
                        )
                        col_p_plazo = st.selectbox(
                            "Columna de Plazo (Meses)",
                            ["(Usar plazo fijo abajo)"] + cols_p,
                            index=(idx_ppla + 1) if idx_ppla is not None else 0,
                        )
                        plazo_default = st.number_input(
                            "Plazo fijo si no hay columna (Meses)", min_value=1, value=12, step=1
                        )
                        col_p_fecha = st.selectbox(
                            "Columna de Fecha Inicio",
                            ["(Usar fecha de hoy)"] + cols_p,
                            index=(idx_pfec + 1) if idx_pfec is not None else 0,
                        )

                    evitar_dup_p = st.checkbox(
                        "Omitir préstamos duplicados (mismo socio, monto y fecha de inicio)", value=True
                    )
                    crear_socio_si_no_existe = st.checkbox(
                        "Crear automáticamente el socio si no existe en la base de datos", value=True
                    )

                    if st.button("🚀 Importar Préstamos a la Base de Datos"):
                        mapa_socios_norm = {k.strip().upper(): v for k, v in dict_socios.items()}
                        importados = 0
                        omitidos_dup = 0
                        no_encontrados = []

                        with motor.begin() as conn:
                            existentes_p = {
                                (r[0], round(float(r[1]), 2), str(r[2]))
                                for r in conn.execute(
                                    text("SELECT socio_id, monto_prestado, fecha_inicio FROM prestamos")
                                ).fetchall()
                            }

                            for _, row in df_raw_p.iterrows():
                                nom_s = (
                                    str(row[col_p_socio]).strip()
                                    if pd.notna(row[col_p_socio])
                                    else ""
                                )
                                if not nom_s or nom_s.lower() in ("nan", "none", "total"):
                                    continue

                                if col_p_apellido != "(Ninguna)" and pd.notna(row[col_p_apellido]):
                                    ape_s = str(row[col_p_apellido]).strip()
                                    if ape_s.lower() not in ("nan", "none"):
                                        nom_s = f"{nom_s} {ape_s}".strip()

                                clave_s = nom_s.upper()
                                sid = mapa_socios_norm.get(clave_s)

                                if sid is None:
                                    if crear_socio_si_no_existe:
                                        res_s = conn.execute(
                                            text(
                                                "INSERT INTO socios (nombre, fecha_registro) VALUES (:n, :f) RETURNING id"
                                            ),
                                            {"n": nom_s, "f": str(datetime.now().date())},
                                        )
                                        sid = res_s.fetchone()[0]
                                        mapa_socios_norm[clave_s] = sid
                                    else:
                                        no_encontrados.append(nom_s)
                                        continue

                                monto_val = limpiar_monto(row[col_p_monto])
                                if monto_val <= 0:
                                    continue

                                if col_p_tasa != "(Usar tasa fija abajo)" and pd.notna(row[col_p_tasa]):
                                    raw_t = str(row[col_p_tasa]).replace("%", "").strip()
                                    if raw_t.lower() in ("", "nan", "none"):
                                        tasa_val = float(tasa_default)
                                    else:
                                        tasa_val = float(raw_t)
                                        if 0 < tasa_val < 1:
                                            tasa_val = tasa_val * 100.0
                                else:
                                    tasa_val = float(tasa_default)

                                if tasa_val < 0 or tasa_val >= 1000:
                                    st.warning(
                                        f"Fila omitida por tasa fuera de rango ({tasa_val}) para '{nom_s}'."
                                    )
                                    continue

                                if col_p_plazo != "(Usar plazo fijo abajo)" and pd.notna(
                                    row[col_p_plazo]
                                ):
                                    raw_pl = str(row[col_p_plazo]).strip()
                                    plazo_val = (
                                        int(float(raw_pl))
                                        if raw_pl.lower() not in ("", "nan", "none")
                                        else int(plazo_default)
                                    )
                                else:
                                    plazo_val = int(plazo_default)

                                if col_p_fecha != "(Usar fecha de hoy)" and pd.notna(
                                    row[col_p_fecha]
                                ):
                                    try:
                                        fecha_ini_val = pd.to_datetime(
                                            row[col_p_fecha], dayfirst=True
                                        ).date()
                                    except Exception:
                                        fecha_ini_val = datetime.now().date()
                                else:
                                    fecha_ini_val = datetime.now().date()

                                if (
                                    evitar_dup_p
                                    and (sid, round(monto_val, 2), str(fecha_ini_val))
                                    in existentes_p
                                ):
                                    omitidos_dup += 1
                                    continue

                                interes_tot = monto_val * (tasa_val / 100.0) * plazo_val
                                monto_tot = monto_val + interes_tot

                                conn.execute(
                                    text("""
                                    INSERT INTO prestamos (
                                        socio_id, monto_prestado, tasa_interes, plazo_meses,
                                        interes_total, monto_total, fecha_inicio, anio
                                    )
                                    VALUES (:s, :mp, :ti, :pl, :it, :mt, :fi, :a)
                                """),
                                    {
                                        "s": sid,
                                        "mp": monto_val,
                                        "ti": tasa_val,
                                        "pl": plazo_val,
                                        "it": interes_tot,
                                        "mt": monto_tot,
                                        "fi": str(fecha_ini_val),
                                        "a": fecha_ini_val.year,
                                    },
                                )
                                existentes_p.add((sid, round(monto_val, 2), str(fecha_ini_val)))
                                importados += 1

                        registrar_bitacora(
                            f"Importación masiva desde Excel: {importados} préstamos registrados."
                        )
                        st.success(
                            f"✅ Se importaron **{importados} préstamo(s)** ({omitidos_dup} duplicados omitidos)."
                        )
                        if no_encontrados:
                            st.warning(
                                f"⚠️ Socios no encontrados: {', '.join(set(no_encontrados))}"
                            )
                        st.rerun()

                except Exception as e:
                    st.error(f"Error al importar préstamos: {e}")

        with tab5:
            st.subheader("📋 Lista Automática de Préstamos y PDF")
            col_lp1, col_lp2 = st.columns(2)
            with col_lp1:
                estado_lp = st.selectbox(
                    "Filtrar por Estado",
                    ["Todos", "Activo", "Cancelado", "Inactivo"],
                    key="estado_lp",
                )
            with col_lp2:
                anio_lp = st.selectbox(
                    "Filtrar por Año",
                    ["Todos"] + list(range(2024, 2031)),
                    index=0,
                    key="anio_lp",
                )

            query_lp = """
                SELECT p.id as "ID", s.nombre as "Socio", p.monto_prestado as "Capital (C$)",
                       p.tasa_interes as "Tasa (%)", p.plazo_meses as "Meses",
                       p.monto_total as "Monto Total (C$)", p.fecha_inicio as "Fecha Inicio",
                       p.estado as "Estado"
                FROM prestamos p
                JOIN socios s ON p.socio_id = s.id
                WHERE 1=1
            """
            params_lp = {}
            if estado_lp != "Todos":
                query_lp += " AND p.estado = :est"
                params_lp["est"] = estado_lp
            if anio_lp != "Todos":
                query_lp += " AND EXTRACT(YEAR FROM p.fecha_inicio) = :a"
                params_lp["a"] = int(anio_lp)
            query_lp += " ORDER BY p.id DESC"

            with motor.connect() as conn:
                df_lista_pr = pd.read_sql(text(query_lp), conn, params=params_lp)

            if not df_lista_pr.empty:
                st.dataframe(df_lista_pr, use_container_width=True)
                tot_cap_lp = float(df_lista_pr["Capital (C$)"].sum())
                tot_cob_lp = float(df_lista_pr["Monto Total (C$)"].sum())

                mc1, mc2 = st.columns(2)
                mc1.metric("📉 Total Capital Prestado", f"C$ {tot_cap_lp:,.2f}")
                mc2.metric("💰 Total a Cobrar (Capital + Interés)", f"C$ {tot_cob_lp:,.2f}")

                filas_pdf_pr = []
                for _, r in df_lista_pr.iterrows():
                    fila_fmt = []
                    for c in df_lista_pr.columns:
                        val = r[c]
                        if "(C$)" in c and pd.notna(val):
                            fila_fmt.append(f"C$ {float(val):,.2f}")
                        elif "(%)" in c and pd.notna(val):
                            fila_fmt.append(f"{float(val):.2f}%")
                        else:
                            fila_fmt.append(str(val) if pd.notna(val) else "-")
                    filas_pdf_pr.append(fila_fmt)

                pdf_lista_pr = generar_lista_pdf(
                    titulo="LISTA DE PRÉSTAMOS COMUNITARIOS",
                    subtitulo=f"Estado: {estado_lp} | Año: {anio_lp}",
                    columnas=list(df_lista_pr.columns),
                    filas=filas_pdf_pr,
                    resumen_texto=f"Capital Total: C$ {tot_cap_lp:,.2f} | Monto Total: C$ {tot_cob_lp:,.2f}",
                )

                cp_e1, cp_e2 = st.columns(2)
                with cp_e1:
                    st.download_button(
                        label="🖨️ Descargar Lista de Préstamos en PDF (Para Imprimir)",
                        data=pdf_lista_pr,
                        file_name=f"lista_prestamos_{estado_lp.lower()}_{anio_lp}.pdf",
                        mime="application/pdf",
                    )
                with cp_e2:
                    st.download_button(
                        label="📥 Descargar Lista en Excel",
                        data=to_excel(df_lista_pr),
                        file_name=f"lista_prestamos_{estado_lp.lower()}_{anio_lp}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
            else:
                st.info("No hay préstamos que coincidan con el filtro seleccionado.")

# ==========================================
# SECCIÓN 5: SIMULADOR DE PRÉSTAMOS
# ==========================================
elif opcion == "🧮 Simulador de Préstamos":
    st.title("🧮 Simulador Financiero de Préstamos")
    sim_monto = st.number_input("Monto a solicitar (C$)", min_value=100.0, value=10000.0, step=500.0)
    sim_tasa = st.number_input("Tasa de interés mensual (%)", min_value=0.0, value=5.0, step=0.5)
    sim_plazo = st.number_input("Plazo en meses", min_value=1, value=12, step=1)

    if st.button("Calcular Proyección"):
        interes_mensual = sim_monto * (sim_tasa / 100.0)
        capital_mensual = sim_monto / sim_plazo
        cuota_total = interes_mensual + capital_mensual
        monto_total_pagar = sim_monto + (interes_mensual * sim_plazo)

        c1, c2, c3 = st.columns(3)
        c1.metric("Cuota Mensual Estimada", f"C$ {cuota_total:,.2f}")
        c2.metric("Interés Total Generado", f"C$ {interes_mensual * sim_plazo:,.2f}")
        c3.metric("Monto Total a Cancelar", f"C$ {monto_total_pagar:,.2f}")

# ==========================================
# SECCIÓN 6: PAGOS DE PRÉSTAMOS
# ==========================================
elif opcion == "📖 Pagos de Préstamos":
    st.title("📖 Registro de Pagos y Abonos")
    with motor.connect() as conn:
        df_prest_activos = pd.read_sql(
            text(
                "SELECT p.id, s.nombre, p.monto_total FROM prestamos p JOIN socios s ON p.socio_id = s.id ORDER BY p.id DESC"
            ),
            conn,
        )

    tab_pg1, tab_pg2, tab_pg3, tab_pg4 = st.tabs([
        "➕ Registrar Pago",
        "📜 Historial de Pagos",
        "✏️ Editar / Eliminar Pago",
        "📤 Importar Pagos (Excel)",
    ])

    with tab_pg1:
        if df_prest_activos.empty:
            st.info("No hay préstamos registrados para recibir pagos.")
        else:
            dict_pres = {
                f"Préstamo #{row['id']} - {row['nombre']} (Total: C$ {float(row['monto_total']):,.2f})": row["id"]
                for _, row in df_prest_activos.iterrows()
            }
            pres_sel = st.selectbox("Seleccione el Préstamo", list(dict_pres.keys()))
            pid = dict_pres[pres_sel]

            with st.form("form_pago_comunitario"):
                monto_pag = st.number_input("Monto Pagado (C$)", min_value=1.0, step=10.0)
                m_cap = st.number_input("Aplicado a Capital (C$)", min_value=0.0, step=10.0)
                m_int = st.number_input("Aplicado a Interés (C$)", min_value=0.0, step=10.0)
                f_pag = st.date_input("Fecha de Pago", datetime.now())
                btn_reg_pago = st.form_submit_button("Registrar Pago y Emitir Recibo")

                if btn_reg_pago:
                    with motor.begin() as conn:
                        conn.execute(
                            text("""
                            INSERT INTO pagos (prestamo_id, monto_pagado, monto_capital, monto_interes, fecha, tipo)
                            VALUES (:pid, :mp, :mc, :mi, :f, 'Abono')
                        """),
                            {
                                "pid": pid,
                                "mp": monto_pag,
                                "mc": m_cap,
                                "mi": m_int,
                                "f": str(f_pag),
                            },
                        )
                    registrar_bitacora(
                        f"Pago de C$ {monto_pag:,.2f} registrado para Préstamo #{pid}"
                    )
                    st.success("¡Pago registrado con éxito!")

                    pdf_bytes = generar_comprobante_generico_pdf(
                        titulo_doc="CAJA DE AHORRO COMUNITARIO",
                        subtitulo="Comprobante de Pago de Préstamo",
                        comprobante_id=f"RECIBO-COM-{pid}",
                        fecha=str(f_pag),
                        persona=pres_sel.split("-")[1].split("(")[0].strip(),
                        detalles_dict={
                            "Abono Capital": f"C$ {m_cap:,.2f}",
                            "Pago Interés": f"C$ {m_int:,.2f}",
                            "TOTAL RECIBIDO": f"C$ {monto_pag:,.2f}",
                        },
                    )
                    st.download_button(
                        label="📄 Descargar Recibo Oficial en PDF",
                        data=pdf_bytes,
                        file_name=f"recibo_pago_{pid}.pdf",
                        mime="application/pdf",
                    )

    with tab_pg2:
        st.subheader("Historial de Pagos Registrados")
        with motor.connect() as conn:
            df_pag_hist = pd.read_sql(
                text("""
                SELECT pg.id as "ID Pago", pg.prestamo_id as "ID Préstamo", s.nombre as "Socio",
                       pg.monto_pagado as "Monto Pagado (C$)", pg.monto_capital as "Capital (C$)",
                       pg.monto_interes as "Interés (C$)", pg.fecha as "Fecha", pg.tipo as "Tipo"
                FROM pagos pg
                JOIN prestamos p ON pg.prestamo_id = p.id
                JOIN socios s ON p.socio_id = s.id
                ORDER BY pg.id DESC
            """),
                conn,
            )
        if not df_pag_hist.empty:
            st.dataframe(df_pag_hist, use_container_width=True)
        else:
            st.info("No hay pagos registrados aún.")

    with tab_pg3:
        st.subheader("Editar o Eliminar Pago")
        with motor.connect() as conn:
            df_pg_edit = pd.read_sql(
                text("""
                SELECT pg.id, pg.prestamo_id, s.nombre as socio, pg.monto_pagado,
                       pg.monto_capital, pg.monto_interes, pg.fecha, pg.tipo
                FROM pagos pg
                JOIN prestamos p ON pg.prestamo_id = p.id
                JOIN socios s ON p.socio_id = s.id
                ORDER BY pg.id DESC
            """),
                conn,
            )

        if df_pg_edit.empty:
            st.info("No hay pagos registrados para modificar.")
        else:
            dict_pg_e = {
                f"Pago #{row['id']} - Préstamo #{row['prestamo_id']} ({row['socio']}) - C$ {float(row['monto_pagado']):,.2f} [{row['fecha']}]": row["id"]
                for _, row in df_pg_edit.iterrows()
            }
            pg_sel_e = st.selectbox("Selecciona el Pago:", list(dict_pg_e.keys()))
            id_pg_e = dict_pg_e[pg_sel_e]
            d_pg = df_pg_edit[df_pg_edit["id"] == id_pg_e].iloc[0]

            with st.form("form_edit_pago_com"):
                e_mp = st.number_input(
                    "Monto Pagado (C$)", value=float(d_pg["monto_pagado"]), min_value=0.0, step=10.0
                )
                e_mc = st.number_input(
                    "Aplicado a Capital (C$)",
                    value=float(d_pg["monto_capital"]),
                    min_value=0.0,
                    step=10.0,
                )
                e_mi = st.number_input(
                    "Aplicado a Interés (C$)",
                    value=float(d_pg["monto_interes"]),
                    min_value=0.0,
                    step=10.0,
                )
                e_fp = st.date_input(
                    "Fecha de Pago", value=pd.to_datetime(d_pg["fecha"]).date()
                )
                e_tp = st.text_input("Tipo", value=d_pg["tipo"] or "Abono")

                cpg1, cpg2 = st.columns(2)
                with cpg1:
                    btn_up_pg = st.form_submit_button("💾 Guardar Cambios")
                with cpg2:
                    btn_del_pg = st.form_submit_button("🗑️ Eliminar Pago")

                if btn_up_pg:
                    with motor.begin() as conn:
                        conn.execute(
                            text("""
                            UPDATE pagos
                            SET monto_pagado = :mp, monto_capital = :mc, monto_interes = :mi, fecha = :f, tipo = :t
                            WHERE id = :id
                        """),
                            {
                                "mp": e_mp,
                                "mc": e_mc,
                                "mi": e_mi,
                                "f": str(e_fp),
                                "t": e_tp,
                                "id": id_pg_e,
                            },
                        )
                    registrar_bitacora(f"Actualización de Pago #{id_pg_e}")
                    st.success("¡Pago actualizado correctamente!")
                    st.rerun()

                if btn_del_pg:
                    with motor.begin() as conn:
                        conn.execute(
                            text("DELETE FROM pagos WHERE id = :id"), {"id": id_pg_e}
                        )
                    registrar_bitacora(f"Eliminación de Pago #{id_pg_e}")
                    st.warning("Pago eliminado.")
                    st.rerun()

    with tab_pg4:
        st.subheader("📤 Importación / Sincronización de Pagos desde Excel")
        st.info(
            "Puedes importar pagos desde una tabla con columnas de **Socio/Préstamo**, **Monto Pagado**, **Capital**, **Interés** y **Fecha**, "
            "o leer automáticamente las columnas **Int. Mes 1..12** y **Abono Mes 1..12** de tu hoja de préstamos."
        )

        df_plantilla_pg = pd.DataFrame({
            "Socio": ["GLENDA CABALLERO", "DARLING TALAVERA"],
            "Monto Pagado": [3620.00, 1500.00],
            "Capital": [0.00, 0.00],
            "Interes": [3620.00, 1500.00],
            "Fecha": [
                datetime.now().strftime("%Y-%m-%d"),
                datetime.now().strftime("%Y-%m-%d"),
            ],
        })
        st.download_button(
            label="📥 Descargar Plantilla de Pagos (.xlsx)",
            data=to_excel(df_plantilla_pg),
            file_name="plantilla_importar_pagos.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        archivo_pg = st.file_uploader(
            "Seleccionar archivo Excel de Pagos",
            type=["xlsx", "xls", "xlsb"],
            key="upload_pagos",
        )

        if archivo_pg is not None:
            try:
                engine_pg = "pyxlsb" if archivo_pg.name.lower().endswith(".xlsb") else None
                xl_pg = pd.ExcelFile(archivo_pg, engine=engine_pg)
                idx_hoja_pg = next(
                    (
                        i
                        for i, h in enumerate(xl_pg.sheet_names)
                        if "pago" in h.lower() or "prest" in h.lower()
                    ),
                    0,
                )
                hoja_pg = st.selectbox(
                    "Selecciona la hoja:", xl_pg.sheet_names, index=idx_hoja_pg, key="hoja_pg"
                )
                fila_enc_pg = st.number_input(
                    "Fila donde están los encabezados (usa 3 si tiene título y subtítulo arriba):",
                    min_value=1,
                    max_value=20,
                    value=3,
                    step=1,
                    key="enc_pg",
                )

                df_raw_pg = leer_hoja_excel(
                    archivo_pg, nombre_hoja=hoja_pg, fila_encabezado=int(fila_enc_pg) - 1
                )
                st.write("**Vista previa de datos detectados:**")
                st.dataframe(df_raw_pg.head(10), use_container_width=True)

                cols_pg = list(df_raw_pg.columns)
                idx_pg_soc = next(
                    (i for i, c in enumerate(cols_pg) if "nombre" in c.lower() or "socio" in c.lower()),
                    0,
                )
                idx_pg_ape = next(
                    (i for i, c in enumerate(cols_pg) if "apellido" in c.lower()), None
                )

                cols_int_mes = [
                    c
                    for c in cols_pg
                    if c.lower().startswith("int. mes") or c.lower().startswith("int mes")
                ]
                cols_ab_mes = [c for c in cols_pg if c.lower().startswith("abono mes")]

                cpg_m1, cpg_m2 = st.columns(2)
                with cpg_m1:
                    col_pg_soc = st.selectbox("Columna de Nombre / Socio *", cols_pg, index=idx_pg_soc)
                    col_pg_ape = st.selectbox(
                        "Columna de Apellidos (Opcional)",
                        ["(Ninguna)"] + cols_pg,
                        index=(idx_pg_ape + 1) if idx_pg_ape is not None else 0,
                    )
                with cpg_m2:
                    modo_meses_pg = st.checkbox(
                        "Leer columnas mensuales (Int. Mes / Abono Mes)",
                        value=(len(cols_int_mes) > 0 or len(cols_ab_mes) > 0),
                    )
                    anio_pg = st.number_input(
                        "Año para los pagos por mes:",
                        min_value=2020,
                        max_value=2100,
                        value=datetime.now().year,
                        step=1,
                    )

                if not modo_meses_pg:
                    idx_pg_mon = next(
                        (
                            i
                            for i, c in enumerate(cols_pg)
                            if "monto" in c.lower()
                            or "pag" in c.lower()
                            or "abono" in c.lower()
                            or "interes" in c.lower()
                        ),
                        0,
                    )
                    idx_pg_cap = next(
                        (i for i, c in enumerate(cols_pg) if "capital" in c.lower()), None
                    )
                    idx_pg_int = next(
                        (
                            i
                            for i, c in enumerate(cols_pg)
                            if "interes" in c.lower() or "interés" in c.lower()
                        ),
                        None,
                    )
                    idx_pg_fec = next(
                        (i for i, c in enumerate(cols_pg) if "fecha" in c.lower()), None
                    )

                    c1_u, c2_u = st.columns(2)
                    with c1_u:
                        col_pg_mon = st.selectbox(
                            "Columna de Monto Pagado *", cols_pg, index=idx_pg_mon
                        )
                        col_pg_cap = st.selectbox(
                            "Columna de Capital (Opcional)",
                            ["(Cero)"] + cols_pg,
                            index=(idx_pg_cap + 1) if idx_pg_cap is not None else 0,
                        )
                    with c2_u:
                        col_pg_int = st.selectbox(
                            "Columna de Interés (Opcional)",
                            ["(Cero)"] + cols_pg,
                            index=(idx_pg_int + 1) if idx_pg_int is not None else 0,
                        )
                        col_pg_fec = st.selectbox(
                            "Columna de Fecha",
                            ["(Usar fecha de hoy)"] + cols_pg,
                            index=(idx_pg_fec + 1) if idx_pg_fec is not None else 0,
                        )

                evitar_dup_pg = st.checkbox(
                    "Omitir pagos idénticos ya registrados (mismo préstamo, monto y fecha)", value=True
                )

                if st.button("🚀 Sincronizar / Importar Pagos"):
                    with motor.connect() as conn:
                        df_pr_map = pd.read_sql(
                            text(
                                "SELECT p.id as prestamo_id, UPPER(TRIM(s.nombre)) as socio_nom FROM prestamos p JOIN socios s ON p.socio_id = s.id ORDER BY p.id DESC"
                            ),
                            conn,
                        )
                        existentes_pg = {
                            (int(r[0]), round(float(r[1]), 2), str(r[2]))
                            for r in conn.execute(
                                text("SELECT prestamo_id, monto_pagado, fecha FROM pagos")
                            ).fetchall()
                        }

                    mapa_prest = {}
                    for _, r in df_pr_map.iterrows():
                        if r["socio_nom"] not in mapa_prest:
                            mapa_prest[r["socio_nom"]] = int(r["prestamo_id"])

                    insertados_pg = 0
                    omitidos_pg = 0
                    sin_prestamo = []

                    with motor.begin() as conn:
                        for _, row in df_raw_pg.iterrows():
                            nom_s = (
                                str(row[col_pg_soc]).strip()
                                if pd.notna(row[col_pg_soc])
                                else ""
                            )
                            if not nom_s or nom_s.lower() in ("nan", "none", "total"):
                                continue
                            if col_pg_ape != "(Ninguna)" and pd.notna(row[col_pg_ape]):
                                ape_s = str(row[col_pg_ape]).strip()
                                if ape_s.lower() not in ("nan", "none"):
                                    nom_s = f"{nom_s} {ape_s}".strip()

                            pid_target = mapa_prest.get(nom_s.upper())
                            if not pid_target:
                                sin_prestamo.append(nom_s)
                                continue

                            if modo_meses_pg:
                                meses_detectados = set()
                                for c in cols_int_mes + cols_ab_mes:
                                    digs = "".join(filter(str.isdigit, c))
                                    if digs:
                                        m_num = int(digs)
                                        if 1 <= m_num <= 12:
                                            meses_detectados.add(m_num)

                                for m_num in sorted(meses_detectados):
                                    c_int = next(
                                        (
                                            c
                                            for c in cols_int_mes
                                            if "".join(filter(str.isdigit, c)) == str(m_num)
                                        ),
                                        None,
                                    )
                                    c_ab = next(
                                        (
                                            c
                                            for c in cols_ab_mes
                                            if "".join(filter(str.isdigit, c)) == str(m_num)
                                        ),
                                        None,
                                    )

                                    val_int = limpiar_monto(row[c_int]) if c_int else 0.0
                                    val_cap = limpiar_monto(row[c_ab]) if c_ab else 0.0
                                    val_tot = round(val_int + val_cap, 2)
                                    if val_tot <= 0:
                                        continue

                                    fecha_pg_m = datetime(int(anio_pg), m_num, 1).date()
                                    if (
                                        evitar_dup_pg
                                        and (pid_target, val_tot, str(fecha_pg_m))
                                        in existentes_pg
                                    ):
                                        omitidos_pg += 1
                                        continue

                                    conn.execute(
                                        text("""
                                        INSERT INTO pagos (prestamo_id, monto_pagado, monto_capital, monto_interes, fecha, tipo)
                                        VALUES (:pid, :mp, :mc, :mi, :f, 'Abono')
                                    """),
                                        {
                                            "pid": pid_target,
                                            "mp": val_tot,
                                            "mc": val_cap,
                                            "mi": val_int,
                                            "f": str(fecha_pg_m),
                                        },
                                    )
                                    existentes_pg.add((pid_target, val_tot, str(fecha_pg_m)))
                                    insertados_pg += 1
                            else:
                                val_tot = round(limpiar_monto(row[col_pg_mon]), 2)
                                if val_tot <= 0:
                                    continue
                                val_cap = (
                                    limpiar_monto(row[col_pg_cap])
                                    if col_pg_cap != "(Cero)"
                                    else 0.0
                                )
                                val_int = (
                                    limpiar_monto(row[col_pg_int])
                                    if col_pg_int != "(Cero)"
                                    else 0.0
                                )

                                if col_pg_fec != "(Usar fecha de hoy)" and pd.notna(
                                    row[col_pg_fec]
                                ):
                                    try:
                                        fecha_pg_u = pd.to_datetime(
                                            row[col_pg_fec], dayfirst=True
                                        ).date()
                                    except Exception:
                                        fecha_pg_u = datetime.now().date()
                                else:
                                    fecha_pg_u = datetime.now().date()

                                if (
                                    evitar_dup_pg
                                    and (pid_target, val_tot, str(fecha_pg_u))
                                    in existentes_pg
                                ):
                                    omitidos_pg += 1
                                    continue

                                conn.execute(
                                    text("""
                                    INSERT INTO pagos (prestamo_id, monto_pagado, monto_capital, monto_interes, fecha, tipo)
                                    VALUES (:pid, :mp, :mc, :mi, :f, 'Abono')
                                """),
                                    {
                                        "pid": pid_target,
                                        "mp": val_tot,
                                        "mc": val_cap,
                                        "mi": val_int,
                                        "f": str(fecha_pg_u),
                                    },
                                )
                                existentes_pg.add((pid_target, val_tot, str(fecha_pg_u)))
                                insertados_pg += 1

                    registrar_bitacora(
                        f"Sincronización de pagos desde Excel: {insertados_pg} pagos registrados."
                    )
                    st.success(
                        f"✅ Sincronización completada: **{insertados_pg} pago(s)** ({omitidos_pg} omitidos)."
                    )
                    if sin_prestamo:
                        st.warning(
                            f"⚠️ Socios sin préstamo registrado: {', '.join(set(sin_prestamo))}"
                        )
                    st.rerun()

            except Exception as e:
                st.error(f"Error al importar pagos: {e}")

# ==========================================
# SECCIÓN 7: EGRESOS Y GASTOS
# ==========================================
elif opcion == "💸 Egresos y Gastos":
    st.title("💸 Control de Egresos y Gastos Operativos")
    with st.form("form_egreso", clear_on_submit=True):
        concepto = st.text_input("Concepto del Gasto *")
        monto = st.number_input("Monto (C$)", min_value=1.0, step=10.0)
        fecha = st.date_input("Fecha", datetime.now())
        responsable = st.text_input("Responsable", value="Administrador")
        btn_e = st.form_submit_button("Registrar Egreso")

        if btn_e:
            if concepto.strip():
                with motor.begin() as conn:
                    conn.execute(
                        text(
                            "INSERT INTO egresos (concepto, monto, fecha, responsable) VALUES (:c, :m, :f, :r)"
                        ),
                        {
                            "c": concepto,
                            "m": monto,
                            "f": str(fecha),
                            "r": responsable,
                        },
                    )
                registrar_bitacora(f"Egreso registrado: {concepto} por C$ {monto:,.2f}")
                st.success("¡Egreso registrado correctamente!")
                st.rerun()
            else:
                st.error("El concepto es obligatorio.")

    with motor.connect() as conn:
        df_eg = pd.read_sql(
            text(
                'SELECT id as "ID", concepto as "Concepto", monto as "Monto", fecha as "Fecha", responsable as "Responsable" FROM egresos ORDER BY fecha DESC'
            ),
            conn,
        )
    if not df_eg.empty:
        st.dataframe(df_eg, use_container_width=True)

# ==========================================
# SECCIÓN 8: ESTADO DE CUENTA
# ==========================================
elif opcion == "📜 Estado de Cuenta":
    st.title("📜 Estado de Cuenta Consolidado")
    with motor.connect() as conn:
        df_socios = pd.read_sql(
            text("SELECT id, nombre FROM socios WHERE estado = 'Activo' ORDER BY nombre ASC"),
            conn,
        )

    if df_socios.empty:
        st.info("No hay socios registrados.")
    else:
        dict_s = dict(zip(df_socios["nombre"], df_socios["id"]))
        soc_sel = st.selectbox("Seleccionar Socio para ver Estado de Cuenta", list(dict_s.keys()))
        sid = dict_s[soc_sel]

        with motor.connect() as conn:
            ahorros_soc = pd.read_sql(
                text(
                    "SELECT monto, fecha, nota FROM ahorros WHERE socio_id = :sid ORDER BY fecha DESC"
                ),
                conn,
                params={"sid": sid},
            )
            prest_soc = pd.read_sql(
                text(
                    "SELECT id, monto_prestado, tasa_interes, monto_total, fecha_inicio, estado FROM prestamos WHERE socio_id = :sid ORDER BY id DESC"
                ),
                conn,
                params={"sid": sid},
            )

        st.subheader(f"Estado de Cuenta de: {soc_sel}")

        pdf_ec_com = generar_estado_cuenta_pdf(
            cliente=soc_sel, df_ahorros=ahorros_soc, df_prestamos=prest_soc
        )
        st.download_button(
            label="🖨️ Generar y Descargar Estado de Cuenta en PDF (Para Imprimir)",
            data=pdf_ec_com,
            file_name=f"estado_cuenta_{soc_sel.replace(' ', '_')}_{datetime.now().strftime('%Y%m%d')}.pdf",
            mime="application/pdf",
        )

        st.markdown("### Ahorros Registrados")
        st.dataframe(ahorros_soc, use_container_width=True)
        st.markdown("### Préstamos Registrados")
        st.dataframe(prest_soc, use_container_width=True)

# ==========================================
# SECCIÓN 9: LIQUIDACIÓN ANUAL DETALLADA
# ==========================================
elif opcion == "🎉 Liquidación Anual":
    st.title("🎉 Liquidación Anual de Intereses y Ahorros por Socio")
    st.caption(
        "Distribución proporcional de ganancias basadas en los depósitos y meses de ahorro de cada socio."
    )

    anio_liq = st.selectbox("Seleccionar Año a Liquidar", [2024, 2025, 2026, 2027], index=2)

    with motor.connect() as conn:
        tot_ah = pd.read_sql(
            text(
                "SELECT COALESCE(SUM(monto), 0) as t FROM ahorros WHERE EXTRACT(YEAR FROM fecha) = :a"
            ),
            conn,
            params={"a": anio_liq},
        )["t"].iloc[0]
        tot_int = pd.read_sql(
            text(
                "SELECT COALESCE(SUM(monto_interes), 0) as t FROM pagos WHERE EXTRACT(YEAR FROM fecha) = :a"
            ),
            conn,
            params={"a": anio_liq},
        )["t"].iloc[0]

        query_liq_socios = """
            SELECT
                s.id as socio_id,
                s.nombre as socio,
                COALESCE(SUM(a.monto), 0) as total_ahorrado,
                COUNT(DISTINCT EXTRACT(MONTH FROM a.fecha)) as meses_con_ahorro
            FROM socios s
            LEFT JOIN ahorros a ON s.id = a.socio_id AND EXTRACT(YEAR FROM a.fecha) = :a
            WHERE s.estado = 'Activo'
            GROUP BY s.id, s.nombre
            HAVING COALESCE(SUM(a.monto), 0) > 0
            ORDER BY s.nombre ASC
        """
        df_liq_socios = pd.read_sql(text(query_liq_socios), conn, params={"a": anio_liq})

    col1, col2 = st.columns(2)
    col1.metric(f"💰 Total Ahorros ({anio_liq})", f"C$ {float(tot_ah):,.2f}")
    col2.metric(f"📈 Total Intereses a Repartir ({anio_liq})", f"C$ {float(tot_int):,.2f}")

    st.markdown("---")
    st.subheader(f"📋 Desglose de Liquidación por Socio ({anio_liq})")

    if not df_liq_socios.empty and float(tot_ah) > 0:
        df_liq_socios["total_ahorrado"] = df_liq_socios["total_ahorrado"].astype(float)
        df_liq_socios["porcentaje_participacion"] = (
            df_liq_socios["total_ahorrado"] / float(tot_ah)
        ) * 100
        df_liq_socios["interes_ganado"] = (
            df_liq_socios["total_ahorrado"] / float(tot_ah)
        ) * float(tot_int)
        df_liq_socios["monto_total_recibir"] = (
            df_liq_socios["total_ahorrado"] + df_liq_socios["interes_ganado"]
        )

        df_mostrar = df_liq_socios.rename(
            columns={
                "socio": "Socio",
                "total_ahorrado": "Total Ahorrado (C$)",
                "meses_con_ahorro": "Meses Ahorrados",
                "porcentaje_participacion": "Participación (%)",
                "interes_ganado": "Interés Ganado (C$)",
                "monto_total_recibir": "Total a Liquidar (C$)",
            }
        )

        st.dataframe(
            df_mostrar[
                [
                    "Socio",
                    "Total Ahorrado (C$)",
                    "Meses Ahorrados",
                    "Participación (%)",
                    "Interés Ganado (C$)",
                    "Total a Liquidar (C$)",
                ]
            ],
            use_container_width=True,
        )

        st.download_button(
            label="📥 Exportar Reporte de Liquidación (Excel)",
            data=to_excel(df_mostrar),
            file_name=f"liquidacion_anual_{anio_liq}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    else:
        st.info(
            f"No hay registros de ahorros o movimiento de liquidación para el año {anio_liq}."
        )

# ==========================================
# SECCIÓN 10: CIERRE MENSUAL Y ANUAL
# ==========================================
elif opcion == "📅 Cierre Mensual y Anual":
    st.title("📅 Cierres Contables Mensuales y Anuales")
    st.caption(
        "Módulo para verificar saldos, congelar periodos contables y guardar históricos de caja."
    )

    col_m, col_a = st.columns(2)
    with col_m:
        meses_dict = {
            1: "Enero",
            2: "Febrero",
            3: "Marzo",
            4: "Abril",
            5: "Mayo",
            6: "Junio",
            7: "Julio",
            8: "Agosto",
            9: "Septiembre",
            10: "Octubre",
            11: "Noviembre",
            12: "Diciembre",
        }
        mes_sel = st.selectbox(
            "Seleccionar Mes del Cierre",
            list(meses_dict.keys()),
            format_func=lambda x: meses_dict[x],
            index=datetime.now().month - 1,
        )
    with col_a:
        anio_sel = st.selectbox(
            "Seleccionar Año del Cierre", [2024, 2025, 2026, 2027], index=2
        )

    st.markdown(f"### 📊 Resumen Mensual: {meses_dict[mes_sel]} {anio_sel}")

    with motor.connect() as conn:
        m_ahorros = pd.read_sql(
            text(
                "SELECT COALESCE(SUM(monto), 0) as t FROM ahorros WHERE EXTRACT(MONTH FROM fecha) = :m AND EXTRACT(YEAR FROM fecha) = :a"
            ),
            conn,
            params={"m": mes_sel, "a": anio_sel},
        )["t"].iloc[0]
        m_prestamos = pd.read_sql(
            text(
                "SELECT COALESCE(SUM(monto_prestado), 0) as t FROM prestamos WHERE EXTRACT(MONTH FROM fecha_inicio) = :m AND EXTRACT(YEAR FROM fecha_inicio) = :a"
            ),
            conn,
            params={"m": mes_sel, "a": anio_sel},
        )["t"].iloc[0]
        m_pagos = pd.read_sql(
            text(
                "SELECT COALESCE(SUM(monto_pagado), 0) as t FROM pagos WHERE EXTRACT(MONTH FROM fecha) = :m AND EXTRACT(YEAR FROM fecha) = :a"
            ),
            conn,
            params={"m": mes_sel, "a": anio_sel},
        )["t"].iloc[0]
        m_egresos = pd.read_sql(
            text(
                "SELECT COALESCE(SUM(monto), 0) as t FROM egresos WHERE EXTRACT(MONTH FROM fecha) = :m AND EXTRACT(YEAR FROM fecha) = :a"
            ),
            conn,
            params={"m": mes_sel, "a": anio_sel},
        )["t"].iloc[0]

        balance_mes = (
            float(m_ahorros) + float(m_pagos)
        ) - (float(m_prestamos) + float(m_egresos))

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("💵 Ahorros del Mes", f"C$ {float(m_ahorros):,.2f}")
    c2.metric("📉 Préstamos Otorgados", f"C$ {float(m_prestamos):,.2f}")
    c3.metric("📥 Cobros / Abonos", f"C$ {float(m_pagos):,.2f}")
    c4.metric("💸 Egresos / Gastos", f"C$ {float(m_egresos):,.2f}")

    st.metric("🏦 Balance Flujo Neto del Mes", f"C$ {balance_mes:,.2f}")

    st.markdown("---")
    if st.button(f"🔒 Confirmar y Procesar Cierre de {meses_dict[mes_sel]} {anio_sel}"):
        with motor.begin() as conn:
            conn.execute(
                text("""
                INSERT INTO cierres_anuales (anio, total_ahorrado, total_intereses)
                VALUES (:a, :ta, :ti)
            """),
                {"a": anio_sel, "ta": float(m_ahorros), "ti": float(m_pagos)},
            )
        registrar_bitacora(f"Cierre contable realizado para {meses_dict[mes_sel]} {anio_sel}")
        st.success(
            f"¡Cierre contable de {meses_dict[mes_sel]} {anio_sel} registrado correctamente!"
        )
        st.rerun()

    st.markdown("---")
    st.subheader("📜 Histórico de Cierres Contables Procesados")
    with motor.connect() as conn:
        df_cierres_hist = pd.read_sql(
            text(
                'SELECT id as "ID", anio as "Año", total_ahorrado as "Total Ahorrado", total_intereses as "Total Ingresos", fecha_cierre as "Fecha de Registro" FROM cierres_anuales ORDER BY fecha_cierre DESC'
            ),
            conn,
        )

    if not df_cierres_hist.empty:
        st.dataframe(df_cierres_hist, use_container_width=True)
    else:
        st.info("Aún no se han guardado cierres contables.")

# ==========================================
# SECCIÓN 11: BITÁCORA DE AUDITORÍA
# ==========================================
elif opcion == "🛡️ Bitácora de Auditoría":
    st.title("🛡️ Bitácora de Auditoría del Sistema")
    with motor.connect() as conn:
        df_bit = pd.read_sql(
            text(
                'SELECT id as "ID", fecha as "Fecha y Hora", usuario as "Usuario", accion as "Acción Realizada" FROM bitacora ORDER BY fecha DESC LIMIT 100'
            ),
            conn,
        )
    if not df_bit.empty:
        st.dataframe(df_bit, use_container_width=True)
    else:
        st.info("La bitácora está vacía.")

# ==========================================
# SECCIÓN 12: MIS PROYECTOS PERSONALES
# ==========================================
elif opcion == "📂 Mis Proyectos Personales":
    st.title("📂 Espacio de Uso Personal y Préstamos Privados")
    st.caption(
        "Gestión independiente de clientes, préstamos personales, ahorros, presupuestos mensuales, gastos propios y reportes PDF."
    )

    p_opcion = st.radio(
        "Selecciona una herramienta personal:",
        [
            "📊 Panel General Personal",
            "👥 Clientes / Socios Personales",
            "💵 Ahorros Personales",
            "🤝 Préstamos Personales",
            "🧮 Simulador Personal",
            "📖 Pagos y Recibos Personales",
            "💸 Egresos y Gastos Personales",
            "📊 Presupuestos y Comparativa de Gastos",
            "📜 Estado de Cuenta Personal",
        ],
        horizontal=True,
    )
    st.markdown("---")

    meses_dict = {
        1: "Enero",
        2: "Febrero",
        3: "Marzo",
        4: "Abril",
        5: "Mayo",
        6: "Junio",
        7: "Julio",
        8: "Agosto",
        9: "Septiembre",
        10: "Octubre",
        11: "Noviembre",
        12: "Diciembre",
    }

    if p_opcion == "📊 Panel General Personal":
        st.subheader("📊 Resumen General de Caja y Cartera (Personal)")
        with motor.connect() as conn:
            pah = pd.read_sql(
                text("SELECT COALESCE(SUM(monto), 0) as t FROM personal_ahorros"), conn
            )["t"].iloc[0]
            ppr = pd.read_sql(
                text(
                    "SELECT COALESCE(SUM(monto_prestado), 0) as t FROM personal_prestamos WHERE estado = 'Activo'"
                ),
                conn,
            )["t"].iloc[0]
            cnt_prestamos = pd.read_sql(
                text("SELECT COUNT(*) as c FROM personal_prestamos WHERE estado = 'Activo'"),
                conn,
            )["c"].iloc[0]
            ppg = pd.read_sql(
                text("SELECT COALESCE(SUM(monto_pagado), 0) as t FROM personal_pagos"),
                conn,
            )["t"].iloc[0]
            peg = pd.read_sql(
                text("SELECT COALESCE(SUM(monto), 0) as t FROM personal_egresos"), conn
            )["t"].iloc[0]

            disp_personal = (
                float(pah) + float(ppg) - float(ppr) - float(peg)
            )

        pc1, pc2, pc3, pc4, pc5 = st.columns(5)
        pc1.metric("💰 Ahorros Personales", f"C$ {float(pah):,.2f}")
        pc2.metric(
            "📉 Préstamos Activos",
            f"C$ {float(ppr):,.2f}",
            delta=f"{cnt_prestamos} préstamo(s)",
        )
        pc3.metric("📥 Cobros Recaudados", f"C$ {float(ppg):,.2f}")
        pc4.metric("💸 Gastos Personales (-)", f"C$ {float(peg):,.2f}")
        pc5.metric("🏦 Disponible en Caja", f"C$ {disp_personal:,.2f}")

    elif p_opcion == "👥 Clientes / Socios Personales":
        st.subheader("Control de Clientes / Socios (Personal)")
        ptab1, ptab2, ptab3 = st.tabs([
            "📋 Listado",
            "➕ Registrar Cliente",
            "✏️ Editar / Eliminar Cliente",
        ])

        with ptab1:
            with motor.connect() as conn:
                df_ps = pd.read_sql(
                    text(
                        'SELECT id as "ID", nombre as "Nombre", telefono as "Teléfono", fecha_registro as "Fecha Registro", estado as "Estado" FROM personal_socios ORDER BY id ASC'
                    ),
                    conn,
                )
            if not df_ps.empty:
                st.dataframe(df_ps, use_container_width=True)
            else:
                st.info("No hay clientes personales registrados.")

        with ptab2:
            with st.form("form_psocio", clear_on_submit=True):
                pnomb = st.text_input("Nombre Completo *")
                ptel = st.text_input("Teléfono / WhatsApp")
                pfecha = st.date_input("Fecha de Registro", datetime.now())
                p_env = st.form_submit_button("Guardar Cliente")
                if p_env:
                    if pnomb.strip():
                        with motor.begin() as conn:
                            conn.execute(
                                text(
                                    "INSERT INTO personal_socios (nombre, telefono, fecha_registro) VALUES (:n, :t, :f)"
                                ),
                                {"n": pnomb, "t": ptel, "f": str(pfecha)},
                            )
                        st.success(f"¡Cliente '{pnomb}' registrado con éxito!")
                        st.rerun()
                    else:
                        st.error("El nombre es obligatorio.")

        with ptab3:
            with motor.connect() as conn:
                df_ps_edit = pd.read_sql(
                    text(
                        "SELECT id, nombre, telefono, fecha_registro, estado FROM personal_socios ORDER BY id DESC"
                    ),
                    conn,
                )
            if df_ps_edit.empty:
                st.info("No hay clientes registrados para editar o eliminar.")
            else:
                dict_ps_e = {
                    f"ID #{row['id']} - {row['nombre']}": row["id"]
                    for _, row in df_ps_edit.iterrows()
                }
                psel_e = st.selectbox("Selecciona Cliente a Modificar:", list(dict_ps_e.keys()))
                psid_e = dict_ps_e[psel_e]
                d_soc = df_ps_edit[df_ps_edit["id"] == psid_e].iloc[0]

                with st.form("form_edit_psocio"):
                    e_pnom = st.text_input("Nombre Completo", value=d_soc["nombre"])
                    e_ptel = st.text_input(
                        "Teléfono / WhatsApp", value=d_soc["telefono"] or ""
                    )
                    e_pfech = st.date_input(
                        "Fecha de Registro", value=pd.to_datetime(d_soc["fecha_registro"]).date()
                    )
                    e_pest = st.selectbox(
                        "Estado",
                        ["Activo", "Inactivo"],
                        index=0 if d_soc["estado"] == "Activo" else 1,
                    )

                    cb1, cb2 = st.columns(2)
                    b_up_ps = cb1.form_submit_button("💾 Guardar Cambios")
                    b_del_ps = cb2.form_submit_button("🗑️ Eliminar Cliente")

                    if b_up_ps:
                        with motor.begin() as conn:
                            conn.execute(
                                text(
                                    "UPDATE personal_socios SET nombre = :n, telefono = :t, fecha_registro = :f, estado = :e WHERE id = :id"
                                ),
                                {
                                    "n": e_pnom,
                                    "t": e_ptel,
                                    "f": str(e_pfech),
                                    "e": e_pest,
                                    "id": psid_e,
                                },
                            )
                        st.success("¡Cliente actualizado correctamente!")
                        st.rerun()

                    if b_del_ps:
                        with motor.begin() as conn:
                            conn.execute(
                                text(
                                    "DELETE FROM personal_pagos WHERE prestamo_id IN (SELECT id FROM personal_prestamos WHERE socio_id = :id)"
                                ),
                                {"id": psid_e},
                            )
                            conn.execute(
                                text("DELETE FROM personal_prestamos WHERE socio_id = :id"),
                                {"id": psid_e},
                            )
                            conn.execute(
                                text("DELETE FROM personal_ahorros WHERE socio_id = :id"),
                                {"id": psid_e},
                            )
                            conn.execute(
                                text("DELETE FROM personal_socios WHERE id = :id"),
                                {"id": psid_e},
                            )
                        st.warning(
                            f"Cliente ID #{psid_e} y sus registros vinculados han sido eliminados."
                        )
                        st.rerun()

    elif p_opcion == "💵 Ahorros Personales":
        st.subheader("Depósitos y Ahorro Personal")
        ptab_a1, ptab_a2 = st.tabs(["➕ Registrar Ahorro", "✏️ Editar / Eliminar Ahorro"])

        tipos_ingreso_opc = [
            "Diezmo del mes",
            "Ofrenda especial",
            "Negocio",
            "Otro",
        ]

        with ptab_a1:
            col_m, col_a = st.columns(2)
            with col_m:
                m_ah = st.selectbox(
                    "Filtrar Mes",
                    list(meses_dict.keys()),
                    format_func=lambda x: meses_dict[x],
                    index=datetime.now().month - 1,
                    key="m_ah",
                )
            with col_a:
                a_ah = st.selectbox("Filtrar Año", [2024, 2025, 2026, 2027], index=2, key="a_ah")

            with motor.connect() as conn:
                tot_mes_ah = pd.read_sql(
                    text(
                        "SELECT COALESCE(SUM(monto), 0) as t FROM personal_ahorros WHERE EXTRACT(MONTH FROM fecha) = :m AND EXTRACT(YEAR FROM fecha) = :a"
                    ),
                    conn,
                    params={"m": m_ah, "a": a_ah},
                )["t"].iloc[0]

            st.metric(
                f"💵 Total Ahorrado en {meses_dict[m_ah]} {a_ah}",
                f"C$ {float(tot_mes_ah):,.2f}",
            )
            st.markdown("---")

            with motor.connect() as conn:
                df_psoc = pd.read_sql(
                    text("SELECT id, nombre FROM personal_socios WHERE estado = 'Activo'"), conn
                )

            if df_psoc.empty:
                st.warning(
                    "No hay socios/clientes activos registrados para depositar ahorros."
                )
            else:
                dict_ps = dict(zip(df_psoc["nombre"], df_psoc["id"]))
                with st.form("form_pahorro", clear_on_submit=True):
                    psel = st.selectbox("Seleccionar Socio/Cliente", list(dict_ps.keys()))
                    tipo_ing_sel = st.selectbox("Tipo de Ingreso *", tipos_ingreso_opc)
                    otro_tipo_ing = st.text_input(
                        "Especifica el tipo de ingreso (si seleccionaste 'Otro')"
                    )
                    pmonto = st.number_input("Monto del Ahorro (C$)", min_value=1.0, step=10.0)
                    pfech = st.date_input("Fecha", datetime.now())
                    pnote = st.text_input("Nota u Observación")
                    pbtn_ah = st.form_submit_button("Registrar Ahorro")

                    if pbtn_ah:
                        sid = dict_ps[psel]
                        if tipo_ing_sel == "Otro":
                            tipo_final = (
                                otro_tipo_ing.strip() if otro_tipo_ing.strip() else "Otro"
                            )
                        else:
                            tipo_final = tipo_ing_sel

                        with motor.begin() as conn:
                            conn.execute(
                                text("""
                                    INSERT INTO personal_ahorros (socio_id, monto, fecha, nota, tipo_ingreso)
                                    VALUES (:s, :m, :f, :n, :ti)
                                """),
                                {
                                    "s": sid,
                                    "m": pmonto,
                                    "f": str(pfech),
                                    "n": pnote,
                                    "ti": tipo_final,
                                },
                            )
                        st.success(
                            f"¡Ahorro personal ({tipo_final}) registrado correctamente!"
                        )
                        st.rerun()

                with motor.connect() as conn:
                    df_pah_hist = pd.read_sql(
                        text("""
                            SELECT a.id, s.nombre as cliente, COALESCE(a.tipo_ingreso, 'Negocio') as tipo_ingreso,
                                   a.monto, a.fecha, a.nota
                            FROM personal_ahorros a
                            JOIN personal_socios s ON a.socio_id = s.id
                            WHERE EXTRACT(MONTH FROM a.fecha) = :m AND EXTRACT(YEAR FROM a.fecha) = :a
                            ORDER BY a.fecha DESC
                        """),
                        conn,
                        params={"m": m_ah, "a": a_ah},
                    )
                if not df_pah_hist.empty:
                    df_pah_show = df_pah_hist.rename(
                        columns={
                            "id": "ID",
                            "cliente": "Cliente",
                            "tipo_ingreso": "Tipo de Ingreso",
                            "monto": "Monto (C$)",
                            "fecha": "Fecha",
                            "nota": "Nota",
                        }
                    )
                    st.dataframe(df_pah_show, use_container_width=True)

        with ptab_a2:
            with motor.connect() as conn:
                df_pa_edit = pd.read_sql(
                    text("""
                        SELECT a.id, s.nombre as cliente, COALESCE(a.tipo_ingreso, 'Negocio') as tipo_ingreso,
                               a.monto, a.fecha, a.nota
                        FROM personal_ahorros a
                        JOIN personal_socios s ON a.socio_id = s.id
                        ORDER BY a.id DESC
                    """),
                    conn,
                )
            if df_pa_edit.empty:
                st.info("No hay depósitos de ahorro registrados para modificar.")
            else:
                dict_pa_e = {
                    f"ID #{row['id']} - {row['cliente']} [{row['tipo_ingreso']}] (C$ {float(row['monto']):,.2f} - {row['fecha']})": row["id"]
                    for _, row in df_pa_edit.iterrows()
                }
                pa_sel_e = st.selectbox("Selecciona Ahorro a Modificar:", list(dict_pa_e.keys()))
                paid_e = dict_pa_e[pa_sel_e]
                d_pah = df_pa_edit[df_pa_edit["id"] == paid_e].iloc[0]

                with st.form("form_edit_pahorro"):
                    tipo_act = d_pah["tipo_ingreso"] or "Negocio"
                    idx_ti = (
                        tipos_ingreso_opc.index(tipo_act)
                        if tipo_act in tipos_ingreso_opc
                        else 3
                    )
                    e_ti_sel = st.selectbox("Tipo de Ingreso", tipos_ingreso_opc, index=idx_ti)
                    e_ti_otro = st.text_input(
                        "Detalle si elegiste 'Otro'",
                        value="" if tipo_act in tipos_ingreso_opc else tipo_act,
                    )
                    m_pam = st.number_input(
                        "Monto (C$)", value=float(d_pah["monto"]), min_value=1.0
                    )
                    m_paf = st.date_input(
                        "Fecha", value=pd.to_datetime(d_pah["fecha"]).date()
                    )
                    m_pan = st.text_input("Nota", value=d_pah["nota"] or "")

                    ca1, ca2 = st.columns(2)
                    b_up_pa = ca1.form_submit_button("💾 Guardar Cambios")
                    b_del_pa = ca2.form_submit_button("🗑️ Eliminar Registro")

                    if b_up_pa:
                        tipo_up = (
                            (e_ti_otro.strip() if e_ti_otro.strip() else "Otro")
                            if e_ti_sel == "Otro"
                            else e_ti_sel
                        )
                        with motor.begin() as conn:
                            conn.execute(
                                text(
                                    "UPDATE personal_ahorros SET monto = :m, fecha = :f, nota = :n, tipo_ingreso = :ti WHERE id = :id"
                                ),
                                {
                                    "m": m_pam,
                                    "f": str(m_paf),
                                    "n": m_pan,
                                    "ti": tipo_up,
                                    "id": paid_e,
                                },
                            )
                        st.success("¡Ahorro actualizado!")
                        st.rerun()

                    if b_del_pa:
                        with motor.begin() as conn:
                            conn.execute(
                                text("DELETE FROM personal_ahorros WHERE id = :id"),
                                {"id": paid_e},
                            )
                        st.warning("Registro de ahorro eliminado.")
                        st.rerun()

    elif p_opcion == "🤝 Préstamos Personales":
        st.subheader("Otorgar y Gestionar Préstamos Personales")
        ptab_p1, ptab_p2 = st.tabs([
            "➕ Otorgar Préstamo",
            "✏️ Editar / Cancelar / Eliminar Préstamo",
        ])

        with ptab_p1:
            col_m, col_a = st.columns(2)
            with col_m:
                m_pr = st.selectbox(
                    "Filtrar Mes",
                    list(meses_dict.keys()),
                    format_func=lambda x: meses_dict[x],
                    index=datetime.now().month - 1,
                    key="m_pr",
                )
            with col_a:
                a_pr = st.selectbox("Filtrar Año", [2024, 2025, 2026, 2027], index=2, key="a_pr")

            with motor.connect() as conn:
                tot_mes_pr = pd.read_sql(
                    text(
                        "SELECT COALESCE(SUM(monto_prestado), 0) as t FROM personal_prestamos WHERE EXTRACT(MONTH FROM fecha_inicio) = :m AND EXTRACT(YEAR FROM fecha_inicio) = :a"
                    ),
                    conn,
                    params={"m": m_pr, "a": a_pr},
                )["t"].iloc[0]
                cnt_mes_pr = pd.read_sql(
                    text(
                        "SELECT COUNT(*) as c FROM personal_prestamos WHERE EXTRACT(MONTH FROM fecha_inicio) = :m AND EXTRACT(YEAR FROM fecha_inicio) = :a"
                    ),
                    conn,
                    params={"m": m_pr, "a": a_pr},
                )["c"].iloc[0]

            st.metric(
                f"📉 Total Préstamos Otorgados en {meses_dict[m_pr]} {a_pr}",
                f"C$ {float(tot_mes_pr):,.2f}",
                delta=f"{cnt_mes_pr} préstamo(s)",
            )
            st.markdown("---")

            with motor.connect() as conn:
                df_psoc = pd.read_sql(
                    text("SELECT id, nombre FROM personal_socios WHERE estado = 'Activo'"), conn
                )

            if df_psoc.empty:
                st.warning(
                    "Primero debes registrar un cliente en la pestaña '👥 Clientes / Socios Personales'."
                )
            else:
                dict_ps = dict(zip(df_psoc["nombre"], df_psoc["id"]))
                with st.form("form_pprestamo"):
                    psoc = st.selectbox("Cliente / Socio", list(dict_ps.keys()))
                    pmonto_p = st.number_input("Monto Prestado (C$)", min_value=100.0, step=100.0)
                    ptasa = st.number_input(
                        "Tasa de Interés Mensual (%)", min_value=0.0, value=5.0
                    )
                    pplazo = st.number_input("Plazo (Meses)", min_value=1, value=12, step=1)
                    pfech_ini = st.date_input("Fecha de Inicio", datetime.now())
                    pbtn_prest = st.form_submit_button("Crear Préstamo")

                    if pbtn_prest:
                        sid = dict_ps[psoc]
                        interes_tot = pmonto_p * (ptasa / 100.0) * pplazo
                        monto_tot = pmonto_p + interes_tot
                        with motor.begin() as conn:
                            res = conn.execute(
                                text("""
                                INSERT INTO personal_prestamos (socio_id, monto_prestado, tasa_interes, plazo_meses, interes_total, monto_total, fecha_inicio)
                                VALUES (:s, :mp, :ti, :pl, :it, :mt, :fi) RETURNING id
                            """),
                                {
                                    "s": sid,
                                    "mp": pmonto_p,
                                    "ti": ptasa,
                                    "pl": pplazo,
                                    "it": interes_tot,
                                    "mt": monto_tot,
                                    "fi": str(pfech_ini),
                                },
                            )
                            new_pr_id = res.fetchone()[0]
                        st.success(f"¡Préstamo #{new_pr_id} registrado correctamente!")
                        st.rerun()

                with motor.connect() as conn:
                    df_pp_hist = pd.read_sql(
                        text(
                            "SELECT p.id, s.nombre as cliente, p.monto_prestado, p.tasa_interes, p.plazo_meses, p.monto_total, p.fecha_inicio, p.estado FROM personal_prestamos p JOIN personal_socios s ON p.socio_id = s.id WHERE EXTRACT(MONTH FROM p.fecha_inicio) = :m AND EXTRACT(YEAR FROM p.fecha_inicio) = :a ORDER BY p.id DESC"
                        ),
                        conn,
                        params={"m": m_pr, "a": a_pr},
                    )
                if not df_pp_hist.empty:
                    st.dataframe(df_pp_hist, use_container_width=True)

        with ptab_p2:
            with motor.connect() as conn:
                df_pp_edit = pd.read_sql(
                    text(
                        "SELECT p.id, s.nombre as cliente, p.monto_prestado, p.tasa_interes, p.plazo_meses, p.monto_total, p.fecha_inicio, p.estado FROM personal_prestamos p JOIN personal_socios s ON p.socio_id = s.id ORDER BY p.id DESC"
                    ),
                    conn,
                )
            if df_pp_edit.empty:
                st.info("No hay préstamos registrados para editar o eliminar.")
            else:
                dict_pp_e = {
                    f"Préstamo #{row['id']} - {row['cliente']} (C$ {row['monto_prestado']:,.2f} - {row['estado']})": row["id"]
                    for _, row in df_pp_edit.iterrows()
                }
                pp_sel_e = st.selectbox("Selecciona Préstamo a Modificar:", list(dict_pp_e.keys()))
                ppid_e = dict_pp_e[pp_sel_e]
                d_ppr = df_pp_edit[df_pp_edit["id"] == ppid_e].iloc[0]

                with st.form("form_edit_pprestamo"):
                    e_monto_p = st.number_input(
                        "Monto Prestado (C$)", value=float(d_ppr["monto_prestado"]), min_value=100.0
                    )
                    e_tasa_p = st.number_input(
                        "Tasa Interés (%)", value=float(d_ppr["tasa_interes"]), min_value=0.0
                    )
                    e_plazo_p = st.number_input(
                        "Plazo (Meses)", value=int(d_ppr["plazo_meses"]), min_value=1
                    )
                    e_fecha_p = st.date_input(
                        "Fecha Inicio", value=pd.to_datetime(d_ppr["fecha_inicio"]).date()
                    )
                    e_estado_p = st.selectbox(
                        "Estado del Préstamo",
                        ["Activo", "Cancelado", "Inactivo"],
                        index=0 if d_ppr["estado"] == "Activo" else 1,
                    )

                    cp1, cp2 = st.columns(2)
                    b_up_pp = cp1.form_submit_button("💾 Guardar Cambios")
                    b_del_pp = cp2.form_submit_button("🗑️ Eliminar Préstamo")

                    if b_up_pp:
                        it_n = e_monto_p * (e_tasa_p / 100.0) * e_plazo_p
                        mt_n = e_monto_p + it_n
                        with motor.begin() as conn:
                            conn.execute(
                                text("""
                                UPDATE personal_prestamos
                                SET monto_prestado = :mp, tasa_interes = :ti, plazo_meses = :pl, interes_total = :it, monto_total = :mt, fecha_inicio = :fi, estado = :e
                                WHERE id = :id
                            """),
                                {
                                    "mp": e_monto_p,
                                    "ti": e_tasa_p,
                                    "pl": e_plazo_p,
                                    "it": it_n,
                                    "mt": mt_n,
                                    "fi": str(e_fecha_p),
                                    "e": e_estado_p,
                                    "id": ppid_e,
                                },
                            )
                        st.success("¡Préstamo actualizado correctamente!")
                        st.rerun()

                    if b_del_pp:
                        with motor.begin() as conn:
                            conn.execute(
                                text("DELETE FROM personal_pagos WHERE prestamo_id = :id"),
                                {"id": ppid_e},
                            )
                            conn.execute(
                                text("DELETE FROM personal_prestamos WHERE id = :id"),
                                {"id": ppid_e},
                            )
                        st.warning(
                            f"Préstamo #{ppid_e} y sus abonos vinculados han sido eliminados."
                        )
                        st.rerun()

    elif p_opcion == "🧮 Simulador Personal":
        st.subheader("Simulador de Préstamos Personales")
        s_monto = st.number_input("Monto a simular (C$)", min_value=100.0, value=5000.0, step=500.0)
        s_tasa = st.number_input("Tasa de interés mensual (%)", min_value=0.0, value=5.0, step=0.5)
        s_plazo = st.number_input("Plazo en meses", min_value=1, value=12, step=1)

        if st.button("Calcular Simulación"):
            interes_mes = s_monto * (s_tasa / 100.0)
            capital_mes = s_monto / s_plazo
            cuota_total = interes_mes + capital_mes
            total_pagar = s_monto + (interes_mes * s_plazo)

            c1, c2, c3 = st.columns(3)
            c1.metric("Cuota Mensual Aprox.", f"C$ {cuota_total:,.2f}")
            c2.metric("Interés Total", f"C$ {interes_mes * s_plazo:,.2f}")
            c3.metric("Monto Total a Pagar", f"C$ {total_pagar:,.2f}")

    elif p_opcion == "📖 Pagos y Recibos Personales":
        st.subheader("Registrar Abono / Pago de Clientes")
        ptab_pg1, ptab_pg2 = st.tabs([
            "➕ Registrar Abono / Pago",
            "✏️ Editar / Eliminar Pago",
        ])

        with ptab_pg1:
            col_m, col_a = st.columns(2)
            with col_m:
                m_pg = st.selectbox(
                    "Filtrar Mes",
                    list(meses_dict.keys()),
                    format_func=lambda x: meses_dict[x],
                    index=datetime.now().month - 1,
                    key="m_pg",
                )
            with col_a:
                a_pg = st.selectbox("Filtrar Año", [2024, 2025, 2026, 2027], index=2, key="a_pg")

            with motor.connect() as conn:
                tot_mes_pg = pd.read_sql(
                    text(
                        "SELECT COALESCE(SUM(monto_pagado), 0) as t FROM personal_pagos WHERE EXTRACT(MONTH FROM fecha) = :m AND EXTRACT(YEAR FROM fecha) = :a"
                    ),
                    conn,
                    params={"m": m_pg, "a": a_pg},
                )["t"].iloc[0]

            st.metric(
                f"📥 Total Cobros Recaudados en {meses_dict[m_pg]} {a_pg}",
                f"C$ {float(tot_mes_pg):,.2f}",
            )
            st.markdown("---")

            with motor.connect() as conn:
                df_pactivo = pd.read_sql(
                    text(
                        "SELECT p.id, s.nombre, p.monto_total FROM personal_prestamos p JOIN personal_socios s ON p.socio_id = s.id WHERE p.estado = 'Activo'"
                    ),
                    conn,
                )

            if df_pactivo.empty:
                st.info(
                    "No hay préstamos personales activos vigentes para registrar cobros."
                )
            else:
                dict_prest = {
                    f"Préstamo #{row['id']} - {row['nombre']} (Total: C$ {row['monto_total']:,.2f})": row["id"]
                    for _, row in df_pactivo.iterrows()
                }
                sel_p = st.selectbox(
                    "Seleccionar Préstamo del Cliente para Pagar", list(dict_prest.keys())
                )
                pid_sel = dict_prest[sel_p]

                with st.form("form_ppago"):
                    m_pagado = st.number_input(
                        "Monto Pagado por el Cliente (C$)", min_value=1.0, step=10.0
                    )
                    m_cap = st.number_input(
                        "Abono Aplicado a Capital (C$)", min_value=0.0, step=10.0
                    )
                    m_int = st.number_input(
                        "Pago Aplicado a Interés (C$)", min_value=0.0, step=10.0
                    )
                    f_pago = st.date_input("Fecha de Pago", datetime.now())
                    b_pago = st.form_submit_button("Registrar Pago del Cliente")

                    if b_pago:
                        with motor.begin() as conn:
                            conn.execute(
                                text("""
                                INSERT INTO personal_pagos (prestamo_id, monto_pagado, monto_capital, monto_interes, fecha, tipo)
                                VALUES (:pid, :mp, :mc, :mi, :f, 'Abono')
                            """),
                                {
                                    "pid": pid_sel,
                                    "mp": m_pagado,
                                    "mc": m_cap,
                                    "mi": m_int,
                                    "f": str(f_pago),
                                },
                            )
                        st.success("¡Pago del cliente registrado correctamente!")
                        st.rerun()

        with ptab_pg2:
            with motor.connect() as conn:
                df_pg_edit = pd.read_sql(
                    text(
                        "SELECT pg.id, s.nombre as cliente, pg.monto_pagado, pg.monto_capital, pg.monto_interes, pg.fecha FROM personal_pagos pg JOIN personal_prestamos pr ON pg.prestamo_id = pr.id JOIN personal_socios s ON pr.socio_id = s.id ORDER BY pg.id DESC"
                    ),
                    conn,
                )
            if df_pg_edit.empty:
                st.info("No hay pagos registrados para editar o eliminar.")
            else:
                dict_pg_e = {
                    f"Pago #{row['id']} - {row['cliente']} (C$ {row['monto_pagado']:,.2f} - {row['fecha']})": row["id"]
                    for _, row in df_pg_edit.iterrows()
                }
                pg_sel_e = st.selectbox("Selecciona Pago a Modificar:", list(dict_pg_e.keys()))
                pgid_e = dict_pg_e[pg_sel_e]
                d_pgo = df_pg_edit[df_pg_edit["id"] == pgid_e].iloc[0]

                with st.form("form_edit_ppago"):
                    e_mpag = st.number_input(
                        "Monto Total Pagado (C$)", value=float(d_pgo["monto_pagado"]), min_value=1.0
                    )
                    e_mcap = st.number_input(
                        "Monto a Capital (C$)", value=float(d_pgo["monto_capital"]), min_value=0.0
                    )
                    e_mint = st.number_input(
                        "Monto a Interés (C$)", value=float(d_pgo["monto_interes"]), min_value=0.0
                    )
                    e_fpag = st.date_input(
                        "Fecha de Pago", value=pd.to_datetime(d_pgo["fecha"]).date()
                    )

                    cpg1, cpg2 = st.columns(2)
                    b_up_pg = cpg1.form_submit_button("💾 Guardar Cambios")
                    b_del_pg = cpg2.form_submit_button("🗑️ Eliminar Pago")

                    if b_up_pg:
                        with motor.begin() as conn:
                            conn.execute(
                                text(
                                    "UPDATE personal_pagos SET monto_pagado = :mp, monto_capital = :mc, monto_interes = :mi, fecha = :f WHERE id = :id"
                                ),
                                {
                                    "mp": e_mpag,
                                    "mc": e_mcap,
                                    "mi": e_mint,
                                    "f": str(e_fpag),
                                    "id": pgid_e,
                                },
                            )
                        st.success("¡Pago actualizado!")
                        st.rerun()

                    if b_del_pg:
                        with motor.begin() as conn:
                            conn.execute(
                                text("DELETE FROM personal_pagos WHERE id = :id"), {"id": pgid_e}
                            )
                        st.warning("Registro de pago eliminado.")
                        st.rerun()

    elif p_opcion == "💸 Egresos y Gastos Personales":
        st.subheader("Control de Gastos y Egresos Personales")
        ptab_eg1, ptab_eg2 = st.tabs(["➕ Registrar Gasto", "✏️ Editar / Eliminar Gasto"])

        with ptab_eg1:
            col_m, col_a = st.columns(2)
            with col_m:
                m_eg = st.selectbox(
                    "Filtrar Mes",
                    list(meses_dict.keys()),
                    format_func=lambda x: meses_dict[x],
                    index=datetime.now().month - 1,
                    key="m_eg",
                )
            with col_a:
                a_eg = st.selectbox("Filtrar Año", [2024, 2025, 2026, 2027], index=2, key="a_eg")

            with motor.connect() as conn:
                tot_mes_eg = pd.read_sql(
                    text(
                        "SELECT COALESCE(SUM(monto), 0) as t FROM personal_egresos WHERE EXTRACT(MONTH FROM fecha) = :m AND EXTRACT(YEAR FROM fecha) = :a"
                    ),
                    conn,
                    params={"m": m_eg, "a": a_eg},
                )["t"].iloc[0]

            st.metric(
                f"💸 Total Gastos en {meses_dict[m_eg]} {a_eg}",
                f"C$ {float(tot_mes_eg):,.2f}",
            )
            st.markdown("---")

            with st.form("form_pegresos", clear_on_submit=True):
                concepto = st.text_input("Concepto / Categoría del Gasto *")
                monto_eg = st.number_input("Monto (C$)", min_value=1.0, step=10.0)
                fecha_eg = st.date_input("Fecha", datetime.now())
                resp = st.text_input("Responsable / Nota", value="Personal")
                btn_eg = st.form_submit_button("Guardar Gasto")

                if btn_eg:
                    if concepto.strip():
                        with motor.begin() as conn:
                            conn.execute(
                                text(
                                    "INSERT INTO personal_egresos (concepto, monto, fecha, responsable) VALUES (:c, :m, :f, :r)"
                                ),
                                {
                                    "c": concepto,
                                    "m": monto_eg,
                                    "f": str(fecha_eg),
                                    "r": resp,
                                },
                            )
                        st.success("¡Gasto registrado correctamente!")
                        st.rerun()
                    else:
                        st.error("El concepto es obligatorio.")

            with motor.connect() as conn:
                df_eg_hist = pd.read_sql(
                    text(
                        'SELECT id as "ID", concepto as "Concepto", monto as "Monto", fecha as "Fecha", responsable as "Responsable" FROM personal_egresos WHERE EXTRACT(MONTH FROM fecha) = :m AND EXTRACT(YEAR FROM fecha) = :a ORDER BY fecha DESC'
                    ),
                    conn,
                    params={"m": m_eg, "a": a_eg},
                )
            if not df_eg_hist.empty:
                st.dataframe(df_eg_hist, use_container_width=True)
            else:
                st.info(f"No hay gastos o egresos registrados en {meses_dict[m_eg]} {a_eg}.")

        with ptab_eg2:
            with motor.connect() as conn:
                df_eg_edit = pd.read_sql(
                    text(
                        "SELECT id, concepto, monto, fecha, responsable FROM personal_egresos ORDER BY id DESC"
                    ),
                    conn,
                )
            if df_eg_edit.empty:
                st.info("No hay gastos registrados para editar o eliminar.")
            else:
                dict_eg_e = {
                    f"Gasto #{row['id']} - {row['concepto']} (C$ {row['monto']:,.2f} - {row['fecha']})": row["id"]
                    for _, row in df_eg_edit.iterrows()
                }
                eg_sel_e = st.selectbox("Selecciona Gasto a Modificar:", list(dict_eg_e.keys()))
                egid_e = dict_eg_e[eg_sel_e]
                d_egr = df_eg_edit[df_eg_edit["id"] == egid_e].iloc[0]

                with st.form("form_edit_pegreso"):
                    e_con = st.text_input("Concepto del Gasto", value=d_egr["concepto"])
                    e_mon = st.number_input("Monto (C$)", value=float(d_egr["monto"]), min_value=1.0)
                    e_feg = st.date_input(
                        "Fecha", value=pd.to_datetime(d_egr["fecha"]).date()
                    )
                    e_res = st.text_input(
                        "Responsable / Nota", value=d_egr["responsable"] or "Personal"
                    )

                    ceg1, ceg2 = st.columns(2)
                    b_up_eg = ceg1.form_submit_button("💾 Guardar Cambios")
                    b_del_eg = ceg2.form_submit_button("🗑️ Eliminar Gasto")

                    if b_up_eg:
                        with motor.begin() as conn:
                            conn.execute(
                                text(
                                    "UPDATE personal_egresos SET concepto = :c, monto = :m, fecha = :f, responsable = :r WHERE id = :id"
                                ),
                                {
                                    "c": e_con,
                                    "m": e_mon,
                                    "f": str(e_feg),
                                    "r": e_res,
                                    "id": egid_e,
                                },
                            )
                        st.success("¡Gasto actualizado!")
                        st.rerun()

                    if b_del_eg:
                        with motor.begin() as conn:
                            conn.execute(
                                text("DELETE FROM personal_egresos WHERE id = :id"), {"id": egid_e}
                            )
                        st.warning("Gasto eliminado.")
                        st.rerun()

    elif p_opcion == "📊 Presupuestos y Comparativa de Gastos":
        st.subheader("📊 Presupuestos Mensuales y Barra Comparativa de Gastos")
        st.caption(
            "Define tu presupuesto mensual por categoría o concepto y compáralo con tus gastos reales del mes."
        )

        col_pm, col_pa = st.columns(2)
        with col_pm:
            mes_pres = st.selectbox(
                "Mes del Presupuesto",
                list(meses_dict.keys()),
                format_func=lambda x: meses_dict[x],
                index=datetime.now().month - 1,
                key="mes_pres",
            )
        with col_pa:
            anio_pres = st.selectbox(
                "Año del Presupuesto", [2024, 2025, 2026, 2027], index=2, key="anio_pres"
            )

        with st.form("form_presupuesto_mes", clear_on_submit=True):
            c_p1, c_p2 = st.columns(2)
            with c_p1:
                cat_pres = st.text_input(
                    "Categoría o Concepto de Gasto * (Ej: Alimentación, Transporte, Servicios, Salud)"
                )
            with c_p2:
                monto_pres = st.number_input(
                    "Monto Presupuestado del Mes (C$) *", min_value=1.0, step=50.0
                )
            btn_guardar_pres = st.form_submit_button(
                "💾 Guardar / Actualizar Presupuesto Mensual"
            )

            if btn_guardar_pres:
                if cat_pres.strip():
                    cat_limpia = cat_pres.strip()
                    with motor.begin() as conn:
                        conn.execute(
                            text("""
                            INSERT INTO personal_presupuestos (mes, anio, categoria, monto_presupuestado)
                            VALUES (:m, :a, :c, :mp)
                            ON CONFLICT (mes, anio, categoria)
                            DO UPDATE SET monto_presupuestado = EXCLUDED.monto_presupuestado
                        """),
                            {
                                "m": int(mes_pres),
                                "a": int(anio_pres),
                                "c": cat_limpia,
                                "mp": float(monto_pres),
                            },
                        )
                    st.success(
                        f"Presupuesto de C$ {monto_pres:,.2f} guardado para '{cat_limpia}' ({meses_dict[mes_pres]} {anio_pres})."
                    )
                    st.rerun()
                else:
                    st.error("Debes indicar una categoría o concepto.")

        with motor.connect() as conn:
            df_pres = pd.read_sql(
                text("""
                SELECT id, categoria, monto_presupuestado
                FROM personal_presupuestos
                WHERE mes = :m AND anio = :a
                ORDER BY categoria ASC
            """),
                conn,
                params={"m": int(mes_pres), "a": int(anio_pres)},
            )

            df_gastos_mes = pd.read_sql(
                text("""
                SELECT concepto, monto
                FROM personal_egresos
                WHERE EXTRACT(MONTH FROM fecha) = :m AND EXTRACT(YEAR FROM fecha) = :a
            """),
                conn,
                params={"m": int(mes_pres), "a": int(anio_pres)},
            )

        gastos_por_cat = {}
        if not df_gastos_mes.empty:
            for _, gr in df_gastos_mes.iterrows():
                clave_g = str(gr["concepto"]).strip().upper()
                gastos_por_cat[clave_g] = gastos_por_cat.get(clave_g, 0.0) + float(gr["monto"])

        categorias_unidas = []
        vistos = set()

        if not df_pres.empty:
            for _, pr in df_pres.iterrows():
                cat_orig = str(pr["categoria"]).strip()
                c_up = cat_orig.upper()
                vistos.add(c_up)
                pres_val = float(pr["monto_presupuestado"])
                real_val = float(gastos_por_cat.get(c_up, 0.0))
                categorias_unidas.append({
                    "Categoría": cat_orig,
                    "Presupuestado (C$)": pres_val,
                    "Gastado Real (C$)": real_val,
                    "Diferencia (C$)": pres_val - real_val,
                })

        for c_up, real_val in gastos_por_cat.items():
            if c_up not in vistos:
                categorias_unidas.append({
                    "Categoría": c_up.title(),
                    "Presupuestado (C$)": 0.0,
                    "Gastado Real (C$)": float(real_val),
                    "Diferencia (C$)": -float(real_val),
                })

        if categorias_unidas:
            df_comp = pd.DataFrame(categorias_unidas)
            tot_p_mes = float(df_comp["Presupuestado (C$)"].sum())
            tot_r_mes = float(df_comp["Gastado Real (C$)"].sum())
            tot_d_mes = tot_p_mes - tot_r_mes

            pm1, pm2, pm3 = st.columns(3)
            pm1.metric("🎯 Total Presupuestado", f"C$ {tot_p_mes:,.2f}")
            pm2.metric("💸 Total Gastado Real", f"C$ {tot_r_mes:,.2f}")
            pm3.metric("⚖️ Disponible / Variación", f"C$ {tot_d_mes:,.2f}")

            st.markdown(
                f"### 📊 Barra Comparativa de Gastos — {meses_dict[mes_pres]} {anio_pres}"
            )
            df_chart = df_comp.set_index("Categoría")[
                ["Presupuestado (C$)", "Gastado Real (C$)"]
            ]
            st.bar_chart(df_chart, use_container_width=True)

            st.markdown("### 📋 Tabla Comparativa Detallada")
            st.dataframe(df_comp, use_container_width=True)

            if not df_pres.empty:
                with st.expander("🗑️ Eliminar un Presupuesto de este Mes"):
                    dict_del_pr = {
                        f"{r['categoria']} (C$ {float(r['monto_presupuestado']):,.2f})": int(
                            r["id"]
                        )
                        for _, r in df_pres.iterrows()
                    }
                    sel_del_pr = st.selectbox(
                        "Selecciona presupuesto a eliminar:", list(dict_del_pr.keys())
                    )
                    if st.button("Eliminar Presupuesto Seleccionado"):
                        with motor.begin() as conn:
                            conn.execute(
                                text("DELETE FROM personal_presupuestos WHERE id = :id"),
                                {"id": dict_del_pr[sel_del_pr]},
                            )
                        st.warning("Presupuesto eliminado.")
                        st.rerun()
        else:
            st.info(
                f"Aún no hay presupuestos ni gastos registrados para {meses_dict[mes_pres]} {anio_pres}."
            )

    elif p_opcion == "📜 Estado de Cuenta Personal":
        st.subheader("📜 Estado de Cuenta Consolidado Personal")

        tipo_vista = st.radio(
            "Selecciona la perspectiva del informe:",
            [
                "🏛️ Vista General del Acreedor (Caja Global)",
                "👤 Vista por Cliente / Socio Individual",
            ],
            horizontal=True,
        )
        st.markdown("---")

        with motor.connect() as conn:
            tot_ahorros_glob = pd.read_sql(
                text("SELECT COALESCE(SUM(monto), 0) as t FROM personal_ahorros"), conn
            )["t"].iloc[0]
            tot_prestamos_glob = pd.read_sql(
                text(
                    "SELECT COALESCE(SUM(monto_prestado), 0) as t FROM personal_prestamos WHERE estado = 'Activo'"
                ),
                conn,
            )["t"].iloc[0]
            cnt_prestamos_glob = pd.read_sql(
                text("SELECT COUNT(*) as c FROM personal_prestamos WHERE estado = 'Activo'"),
                conn,
            )["c"].iloc[0]
            tot_pagos_glob = pd.read_sql(
                text("SELECT COALESCE(SUM(monto_pagado), 0) as t FROM personal_pagos"),
                conn,
            )["t"].iloc[0]
            tot_egresos_glob = pd.read_sql(
                text("SELECT COALESCE(SUM(monto), 0) as t FROM personal_egresos"), conn
            )["t"].iloc[0]

            caja_efectivo_acreedor = (
                float(tot_ahorros_glob)
                + float(tot_pagos_glob)
                - float(tot_prestamos_glob)
                - float(tot_egresos_glob)
            )

        if tipo_vista == "🏛️ Vista General del Acreedor (Caja Global)":
            st.markdown("### 🏛️ Balance General del Acreedor (Administrador)")
            st.caption(
                "Resumen consolidado de todo el capital en circulación, cobros y gastos."
            )

            c1, c2, c3, c4, c5 = st.columns(5)
            c1.metric("💰 Fondo Ahorros Recibidos", f"C$ {float(tot_ahorros_glob):,.2f}")
            c2.metric(
                "📉 Capital Prestado Saliente",
                f"C$ {float(tot_prestamos_glob):,.2f}",
                delta=f"{cnt_prestamos_glob} préstamo(s) activo(s)",
            )
            c3.metric("📥 Cobros Recaudados (+)", f"C$ {float(tot_pagos_glob):,.2f}")
            c4.metric("💸 Gastos / Egresos (-)", f"C$ {float(tot_egresos_glob):,.2f}")
            c5.metric(
                "🏦 Efectivo Restante en Caja", f"C$ {caja_efectivo_acreedor:,.2f}"
            )

            st.markdown("---")
            st.markdown("### 📋 Resumen de Cartera General de Clientes")
            with motor.connect() as conn:
                df_cartera = pd.read_sql(
                    text("""
                    SELECT p.id as "ID Préstamo", s.nombre as "Cliente", p.monto_prestado as "Monto Capital (C$)",
                           p.tasa_interes as "Tasa (%)", p.monto_total as "Total a Cobrar (C$)", p.fecha_inicio as "Fecha Inicio", p.estado as "Estado"
                    FROM personal_prestamos p
                    JOIN personal_socios s ON p.socio_id = s.id
                    ORDER BY p.id DESC
                """),
                    conn,
                )

            if not df_cartera.empty:
                st.dataframe(df_cartera, use_container_width=True)
            else:
                st.info("No hay préstamos registrados en la cartera.")

        else:
            with motor.connect() as conn:
                df_psoc = pd.read_sql(
                    text("SELECT id, nombre FROM personal_socios WHERE estado = 'Activo'"), conn
                )

            if df_psoc.empty:
                st.info("No hay clientes personales registrados.")
            else:
                dict_ps = dict(zip(df_psoc["nombre"], df_psoc["id"]))
                psel = st.selectbox("Seleccionar Cliente / Socio", list(dict_ps.keys()))
                sid = dict_ps[psel]

                with motor.connect() as conn:
                    ah_p = pd.read_sql(
                        text("""
                            SELECT COALESCE(tipo_ingreso, 'Negocio') as tipo_ingreso,
                                   monto, fecha, nota
                            FROM personal_ahorros
                            WHERE socio_id = :sid
                            ORDER BY fecha DESC
                        """),
                        conn,
                        params={"sid": sid},
                    )
                    pr_p = pd.read_sql(
                        text(
                            "SELECT id, monto_prestado, tasa_interes, monto_total, fecha_inicio, estado FROM personal_prestamos WHERE socio_id = :sid"
                        ),
                        conn,
                        params={"sid": sid},
                    )

                    tot_ahorro_c = pd.read_sql(
                        text(
                            "SELECT COALESCE(SUM(monto), 0) as t FROM personal_ahorros WHERE socio_id = :sid"
                        ),
                        conn,
                        params={"sid": sid},
                    )["t"].iloc[0]
                    tot_prestamo_c = pd.read_sql(
                        text(
                            "SELECT COALESCE(SUM(monto_prestado), 0) as t FROM personal_prestamos WHERE socio_id = :sid AND estado = 'Activo'"
                        ),
                        conn,
                        params={"sid": sid},
                    )["t"].iloc[0]
                    cnt_prestamo_c = pd.read_sql(
                        text(
                            "SELECT COUNT(*) as c FROM personal_prestamos WHERE socio_id = :sid AND estado = 'Activo'"
                        ),
                        conn,
                        params={"sid": sid},
                    )["c"].iloc[0]
                    tot_pagos_c = pd.read_sql(
                        text(
                            "SELECT COALESCE(SUM(p.monto_pagado), 0) as t FROM personal_pagos p JOIN personal_prestamos pr ON p.prestamo_id = pr.id WHERE pr.socio_id = :sid"
                        ),
                        conn,
                        params={"sid": sid},
                    )["t"].iloc[0]

                st.markdown(f"### 👤 Estado de Cuenta Individual: {psel}")
                c1, c2, c3 = st.columns(3)
                c1.metric("💰 Ahorro Total de este Cliente", f"C$ {float(tot_ahorro_c):,.2f}")
                c2.metric(
                    "📉 Saldo Deudor en Préstamos",
                    f"C$ {float(tot_prestamo_c):,.2f}",
                    delta=f"{cnt_prestamo_c} préstamo(s)",
                )
                c3.metric(
                    "📥 Total Abonado por el Cliente", f"C$ {float(tot_pagos_c):,.2f}"
                )

                st.markdown("---")
                st.markdown("### Ahorros Registrados")
                if not ah_p.empty:
                    df_ah_p_mostrar = ah_p.rename(
                        columns={
                            "tipo_ingreso": "Tipo de Ingreso",
                            "monto": "Monto (C$)",
                            "fecha": "Fecha",
                            "nota": "Nota",
                        }
                    )
                    st.dataframe(df_ah_p_mostrar, use_container_width=True)
                else:
                    st.info("Sin registros de ahorros.")

                st.markdown("### Préstamos Asignados")
                if not pr_p.empty:
                    st.dataframe(pr_p, use_container_width=True)
                else:
                    st.info("Este socio no tiene préstamos activos.")

                pdf_ec = generar_estado_cuenta_pdf(
                    cliente=psel, df_ahorros=ah_p, df_prestamos=pr_p
                )
                st.download_button(
                    "📄 Descargar Estado de Cuenta del Cliente (PDF)",
                    pdf_ec,
                    f"estado_cuenta_{sid}.pdf",
                    "application/pdf",
                )
