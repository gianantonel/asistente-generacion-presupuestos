# app_v1.py
# Streamlit UI para asistente de generación de presupuesto (materiales desde SQLite)
# Requisitos: streamlit pandas openpyxl reportlab

from __future__ import annotations

import io
import re
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

# PDF (ReportLab)
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors


# -----------------------------
# Config / Paths
# -----------------------------
APP_DIR = Path(__file__).parent
DB_PATH = APP_DIR / "materiales.db"
LOGO_PATH = APP_DIR / "logo_ghea.png"
TABLE_NAME = "materiales"


# -----------------------------
# Helpers
# -----------------------------
def load_materials_from_sqlite(db_path: Path) -> pd.DataFrame:
    if not db_path.exists():
        raise FileNotFoundError(
            f"No se encontró la base de datos en: {db_path}\n"
            f"Asegurate de tener '{db_path.name}' en la misma carpeta que app_v1.py."
        )

    with sqlite3.connect(db_path) as con:
        df = pd.read_sql_query(
            f"""
            SELECT
                material,
                tipo,
                tamano,
                peso_unitario_texto,
                peso_valor,
                peso_unidad
            FROM {TABLE_NAME}
            ORDER BY material, tipo, tamano
            """,
            con,
        )

    # Normalización
    for c in ["material", "tipo", "tamano", "peso_unitario_texto", "peso_unidad"]:
        df[c] = df[c].astype(str).str.strip()

    df["peso_valor"] = pd.to_numeric(df["peso_valor"], errors="coerce")
    df = df.dropna(subset=["peso_valor"])
    df = df[df["peso_valor"] > 0].copy()

    return df


def unit_label_from_peso_unidad(peso_unidad: str) -> str:
    u = (peso_unidad or "").strip().lower()
    if u == "kg/m":
        return "m"
    if u == "kg/m²" or u == "kg/m2":
        return "m²"
    return "unid"


def parse_quantity(text: str) -> float:
    """
    Acepta:
      - '8.8'
      - '8,8'
      - '1234'
    Rechaza:
      - vacío
      - letras
      - separadores raros (espacios, etc.)
    Nota: '.' o ',' se interpreta como separador DECIMAL (no miles).
    """
    if text is None:
        raise ValueError("Ingresá una cantidad.")

    t = str(text).strip()
    if not t:
        raise ValueError("Ingresá una cantidad.")

    # Permitimos números, coma y punto; no espacios
    if " " in t:
        raise ValueError("No uses espacios. Ej: 2,5 o 2.5")

    # Si tiene ambos, es ambiguo
    if "," in t and "." in t:
        raise ValueError("Usá solo coma O solo punto como decimal (ej: 2,5 o 2.5).")

    # Convertimos coma a punto
    t = t.replace(",", ".")

    # Validación básica: número con un solo punto decimal
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)?", t):
        raise ValueError("Formato inválido. Ejemplos válidos: 2,5  |  2.5  |  1234")

    v = float(t)
    if v <= 0:
        raise ValueError("La cantidad debe ser mayor a 0.")
    return v


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8")


def to_excel_bytes(df: pd.DataFrame, sheet_name: str = "Presupuesto") -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name)
    return output.getvalue()


def to_pdf_bytes(project: str, client: str, df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )

    styles = getSampleStyleSheet()
    story = []

    title = "Asistente de Generación de Presupuesto"
    story.append(Paragraph(f"<b>{title}</b>", styles["Title"]))
    story.append(Spacer(1, 6 * mm))

    meta = f"""
    <b>Proyecto:</b> {project}<br/>
    <b>Cliente:</b> {client}<br/>
    <b>Fecha:</b> {datetime.now().strftime("%Y-%m-%d %H:%M")}
    """
    story.append(Paragraph(meta, styles["BodyText"]))
    story.append(Spacer(1, 6 * mm))

    cols = ["Material", "Tipo", "Tamaño", "Cantidad", "Peso unitario", "Peso Total"]
    data = [cols] + df[cols].values.tolist()

    table = Table(data, colWidths=[30 * mm, 30 * mm, 60 * mm, 20 * mm, 28 * mm, 28 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EFEFEF")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAFAFA")]),
            ]
        )
    )
    story.append(table)

    doc.build(story)
    return buf.getvalue()


def ensure_state():
    st.session_state.setdefault("step", 1)  # 1 datos, 2 selección, 3 revisión, 4 descargas
    st.session_state.setdefault("project_name", "")
    st.session_state.setdefault("client_name", "")
    st.session_state.setdefault("selected_items", [])  # <-- NO usar 'items'
    st.session_state.setdefault("final_df", None)
    st.session_state.setdefault("edit_mode", False)


def add_or_merge_item(items: list[dict], new_item: dict) -> list[dict]:
    key = (new_item["Material"], new_item["Tipo"], new_item["Tamaño"])
    for it in items:
        if (it["Material"], it["Tipo"], it["Tamaño"]) == key:
            it["Cantidad"] = float(it["Cantidad"]) + float(new_item["Cantidad"])
            it["Peso Total"] = round(float(it["Cantidad"]) * float(it["Peso valor"]), 3)
            return items
    items.append(new_item)
    return items


def build_final_table(items: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(items).copy()

    # Recalcular siempre desde peso_valor (por seguridad)
    df["Cantidad"] = pd.to_numeric(df["Cantidad"], errors="coerce")
    df["Peso valor"] = pd.to_numeric(df["Peso valor"], errors="coerce")
    df = df.dropna(subset=["Cantidad", "Peso valor"])
    df = df[df["Cantidad"] > 0].copy()

    df["Peso Total"] = (df["Cantidad"] * df["Peso valor"]).round(3)

    out = df[["Material", "Tipo", "Tamaño", "Cantidad", "Peso unitario", "Peso Total"]].copy()

    total = round(float(out["Peso Total"].sum()), 3)
    total_row = pd.DataFrame([{
        "Material": "TOTAL",
        "Tipo": "",
        "Tamaño": "",
        "Cantidad": "",
        "Peso unitario": "",
        "Peso Total": total
    }])
    out = pd.concat([out, total_row], ignore_index=True)
    return out


def recompute_from_db(df_edit: pd.DataFrame, materials_df: pd.DataFrame) -> pd.DataFrame:
    """
    Recalcula Peso unitario y Peso Total usando la DB (match por material/tipo/tamaño).
    Filas no matcheables se descartan para evitar inconsistencias.
    """
    rows = []
    for _, r in df_edit.iterrows():
        if str(r.get("Material", "")).strip().upper() == "TOTAL":
            continue

        material = str(r.get("Material", "")).strip()
        tipo = str(r.get("Tipo", "")).strip()
        tamano = str(r.get("Tamaño", "")).strip()

        try:
            cant = float(r.get("Cantidad"))
        except Exception:
            continue
        if cant <= 0:
            continue

        match = materials_df[
            (materials_df["material"] == material)
            & (materials_df["tipo"] == tipo)
            & (materials_df["tamano"] == tamano)
        ]
        if match.empty:
            continue

        m = match.iloc[0]
        pv = float(m["peso_valor"])
        pu_text = str(m["peso_unitario_texto"]).strip()
        pt = round(cant * pv, 3)

        rows.append({
            "Material": material,
            "Tipo": tipo,
            "Tamaño": tamano,
            "Cantidad": cant,
            "Peso unitario": pu_text,
            "Peso Total": pt,
            "Peso valor": pv,
        })

    # reconstruir con TOTAL
    base = pd.DataFrame(rows)
    if base.empty:
        return pd.DataFrame(columns=["Material", "Tipo", "Tamaño", "Cantidad", "Peso unitario", "Peso Total"])

    total = round(float(base["Peso Total"].sum()), 3)
    visible = base[["Material", "Tipo", "Tamaño", "Cantidad", "Peso unitario", "Peso Total"]].copy()
    visible = pd.concat([visible, pd.DataFrame([{
        "Material": "TOTAL", "Tipo": "", "Tamaño": "", "Cantidad": "", "Peso unitario": "", "Peso Total": total
    }])], ignore_index=True)
    return visible


# -----------------------------
# UI
# -----------------------------
st.set_page_config(page_title="Asistente de Presupuesto", layout="wide")
ensure_state()

# Header
col_logo, col_title = st.columns([1, 6], vertical_alignment="center")
with col_logo:
    if LOGO_PATH.exists():
        st.image(str(LOGO_PATH), width=130)
with col_title:
    st.title("Bienvenido al Asistente de Generacióon de Presupuesto:")

st.caption(
    "Seleccione un item de Material, luego un Tipo, después un Tamaño y por último una cantidad y para añadir un nuevo item presione el botón \"+\". "
    "Al finalizar presione Guardar y podrá revisar el listado final antes de poder exportarlo a Excel, como .csv o como PDF."
)
st.divider()

# Load DB
try:
    materials_df = load_materials_from_sqlite(DB_PATH)
except Exception as e:
    st.error(str(e))
    st.stop()


# -----------------------------
# Step 1: Datos proyecto (form para evitar doble click)
# -----------------------------
if st.session_state["step"] == 1:
    st.subheader("Datos del proyecto")

    with st.form("project_form", clear_on_submit=False):
        c1, c2 = st.columns(2)
        with c1:
            project = st.text_input(
                "Nombre de Proyecto a presupuestar",
                value=st.session_state["project_name"],
                placeholder="Ej: Portón corredizo - Calle San Martín 123",
            )
        with c2:
            client = st.text_input(
                "Nombre de Cliente",
                value=st.session_state["client_name"],
                placeholder="Ej: Juan Pérez / Empresa XYZ",
            )

        submit = st.form_submit_button("Siguiente", type="primary")

    if submit:
        if not project.strip() or not client.strip():
            st.warning("Completá 'Nombre de Proyecto' y 'Nombre de Cliente' antes de continuar.")
        else:
            st.session_state["project_name"] = project.strip()
            st.session_state["client_name"] = client.strip()
            st.session_state["step"] = 2
            st.session_state["final_df"] = None
            st.session_state["edit_mode"] = False
            st.rerun()


# -----------------------------
# Step 2: Selección
# -----------------------------
elif st.session_state["step"] == 2:
    st.subheader("Selección de materiales")

    material_options = sorted(materials_df["material"].unique().tolist())
    selected_material = st.selectbox("Material", material_options, key="sel_material")

    tipos_df = materials_df[materials_df["material"] == selected_material]
    tipo_options = sorted(tipos_df["tipo"].unique().tolist())
    selected_tipo = st.selectbox("Tipo", tipo_options, key="sel_tipo")

    tamanos_df = tipos_df[tipos_df["tipo"] == selected_tipo]
    tamano_options = sorted(tamanos_df["tamano"].unique().tolist())
    selected_tamano = st.selectbox("Tamaño", tamano_options, key="sel_tamano")

    row = tamanos_df[tamanos_df["tamano"] == selected_tamano].iloc[0]
    peso_valor = float(row["peso_valor"])
    peso_unidad = str(row["peso_unidad"]).strip()
    peso_texto = str(row["peso_unitario_texto"]).strip()

    unidad_cantidad = unit_label_from_peso_unidad(peso_unidad)

    c3, c4 = st.columns([2, 3], vertical_alignment="center")
    with c3:
        cantidad_txt = st.text_input(
            f"Cantidad ({unidad_cantidad})",
            value="",
            placeholder="Ej: 2,5",
            help=(
                "Formato aceptado: 8.8 o 8,8 (decimal). "
                "No uses separadores de miles: escribí 1234 (no 1.234)."
            ),
            key="cantidad_txt",
        )
    with c4:
        st.info(f"⚙️ Peso unitario: **{peso_texto}**  |  Unidad: **{peso_unidad}**")

    add_col1, add_col2 = st.columns([6, 1])
    with add_col2:
        if st.button("＋", type="primary", use_container_width=True):
            try:
                cantidad = parse_quantity(cantidad_txt)
                new_item = {
                    "Material": selected_material,
                    "Tipo": selected_tipo,
                    "Tamaño": selected_tamano,
                    "Cantidad": float(cantidad),
                    "Peso unitario": peso_texto,
                    "Peso valor": float(peso_valor),
                    "Peso Total": round(float(cantidad) * float(peso_valor), 3),
                }
                st.session_state["selected_items"] = add_or_merge_item(st.session_state["selected_items"], new_item)
                # limpiar input
                st.session_state["cantidad_txt"] = ""
                st.rerun()
            except Exception as e:
                st.error(str(e))

    st.markdown("### Items agregados")
    items = st.session_state["selected_items"]
    if items:
        preview_df = pd.DataFrame(items)[["Material", "Tipo", "Tamaño", "Cantidad", "Peso unitario", "Peso Total"]].copy()
        st.dataframe(preview_df, use_container_width=True, hide_index=True)
    else:
        st.caption("Todavía no agregaste items.")

    b1, b2, b3 = st.columns([1, 1, 5])
    with b1:
        if st.button("Volver"):
            st.session_state["step"] = 1
            st.rerun()

    with b2:
        if st.button("Guardar", type="primary"):
            if not st.session_state["selected_items"]:
                st.warning("Agregá al menos un item antes de Guardar.")
            else:
                final_df = build_final_table(st.session_state["selected_items"])
                st.session_state["final_df"] = final_df
                st.session_state["step"] = 3
                st.session_state["edit_mode"] = False
                st.rerun()


# -----------------------------
# Step 3: Revisión / Editar / Confirmar
# -----------------------------
elif st.session_state["step"] == 3:
    st.subheader("Revisión final")

    final_df = st.session_state.get("final_df")
    if final_df is None or final_df.empty:
        st.warning("No hay tabla final. Volvé y guardá los items.")
        st.session_state["step"] = 2
        st.rerun()

    if st.session_state["edit_mode"]:
        st.markdown("### Editar tabla (manual)")

        edited = st.data_editor(
            final_df,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            column_config={
                "Cantidad": st.column_config.TextColumn(),
                "Peso Total": st.column_config.NumberColumn(format="%.3f"),
            },
        )

        cA, cB, cC, cD = st.columns([1, 1, 1, 5])
        with cA:
            if st.button("Aplicar cambios", type="primary"):
                # Recalcular TOTAL desde lo editado (sumando Peso Total numérico)
                df_no_total = edited[edited["Material"].astype(str).str.upper() != "TOTAL"].copy()
                df_no_total["Peso Total"] = pd.to_numeric(df_no_total["Peso Total"], errors="coerce")
                df_no_total = df_no_total.dropna(subset=["Peso Total"])
                total = round(float(df_no_total["Peso Total"].sum()), 3)

                out = df_no_total.copy()
                out = pd.concat([out, pd.DataFrame([{
                    "Material": "TOTAL", "Tipo": "", "Tamaño": "", "Cantidad": "", "Peso unitario": "", "Peso Total": total
                }])], ignore_index=True)

                st.session_state["final_df"] = out
                st.success("Cambios aplicados.")
                st.rerun()

        with cB:
            if st.button("Recalcular desde DB"):
                # Recalcula usando DB (descarta filas no matcheables)
                out = recompute_from_db(edited, materials_df)
                if out.empty:
                    st.warning("No se pudo recalcular: revisá Material/Tipo/Tamaño.")
                else:
                    st.session_state["final_df"] = out
                    st.success("Recalculado desde DB.")
                    st.rerun()

        with cC:
            if st.button("Terminar edición"):
                st.session_state["edit_mode"] = False
                st.rerun()

    else:
        st.dataframe(final_df, use_container_width=True, hide_index=True)

        c1, c2, c3 = st.columns([1, 1, 6])
        with c1:
            if st.button("Editar"):
                st.session_state["edit_mode"] = True
                st.rerun()

        with c2:
            if st.button("Confirmar Presupuesto", type="primary"):
                st.session_state["step"] = 4
                st.rerun()


# -----------------------------
# Step 4: Descargas
# -----------------------------
elif st.session_state["step"] == 4:
    st.subheader("Presupuesto confirmado")

    final_df = st.session_state.get("final_df")
    if final_df is None or final_df.empty:
        st.warning("No hay tabla final para exportar.")
        st.session_state["step"] = 3
        st.rerun()

    st.success("¡Listo! Podés descargar el presupuesto en el formato que prefieras.")
    st.dataframe(final_df, use_container_width=True, hide_index=True)

    project = st.session_state["project_name"]
    client = st.session_state["client_name"]

    csv_bytes = to_csv_bytes(final_df)
    xlsx_bytes = to_excel_bytes(final_df, sheet_name="Presupuesto")
    pdf_bytes = to_pdf_bytes(project, client, final_df)

    safe_project = re.sub(r"[^a-zA-Z0-9_-]+", "_", project).strip("_") or "proyecto"

    d1, d2, d3, d4 = st.columns([1, 1, 1, 4])
    with d1:
        st.download_button(
            "Descargar como Planilla Excel",
            data=xlsx_bytes,
            file_name=f"presupuesto_{safe_project}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
    with d2:
        st.download_button(
            "Descargar como .csv",
            data=csv_bytes,
            file_name=f"presupuesto_{safe_project}.csv",
            mime="text/csv",
            use_container_width=True,
        )
    with d3:
        st.download_button(
            "Descargar como PDF",
            data=pdf_bytes,
            file_name=f"presupuesto_{safe_project}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )

    if st.button("Editar"):
        st.session_state["step"] = 3
        st.session_state["edit_mode"] = True
        st.rerun()
