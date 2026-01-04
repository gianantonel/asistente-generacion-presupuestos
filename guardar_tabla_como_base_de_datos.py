# guardar_tabla_como_base_de_datos.py
"""
Lee el CSV generado (materiales_metalurgica_pesos.csv) y crea una base de datos SQLite
con una tabla 'materiales' lista para usar.

- No inserta filas con peso vacío/nulo/0 (por las dudas).
- Normaliza el peso a:
    - peso_valor (float)
    - peso_unidad ('kg/m' o 'kg/m²')
- Crea índices útiles para búsquedas por Material/Tipo/Tamaño.
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
from pathlib import Path
from typing import Optional, Tuple

import pandas as pd


WEIGHT_RE = re.compile(r"^\s*([0-9]+(?:[.,][0-9]+)?)\s*(kg/m²|kg/m)\s*$", re.IGNORECASE)


def parse_weight(s: str) -> Tuple[float, str]:
    """
    Convierte strings como '2.410 kg/m' o '12.60 kg/m²' a (2.41, 'kg/m').
    Acepta coma o punto decimal.
    """
    if s is None:
        raise ValueError("Peso unitario es None")

    s = str(s).strip()
    m = WEIGHT_RE.match(s)
    if not m:
        raise ValueError(f"Formato de peso inválido: {s!r}")

    num_raw, unit = m.group(1), m.group(2)
    num = float(num_raw.replace(",", "."))
    unit = unit.lower()
    return num, unit


def build_db(csv_path: Path, db_path: Path, table_name: str = "materiales") -> None:
    if not csv_path.exists():
        raise FileNotFoundError(f"No existe el CSV: {csv_path}")

    df = pd.read_csv(csv_path)

    required_cols = ["Material", "Tipo", "Tamaño", "Peso unitario"]
    missing = [c for c in required_cols if c not in df.columns]
    if missing:
        raise ValueError(f"Faltan columnas requeridas en el CSV: {missing}")

    # Limpieza básica
    for col in ["Material", "Tipo", "Tamaño", "Peso unitario"]:
        df[col] = df[col].astype(str).str.strip()

    # Filtrar por las dudas (no queremos vacíos, nulos o cero)
    df = df[df["Peso unitario"].str.len() > 0].copy()

    # Parse peso
    peso_valor: list[float] = []
    peso_unidad: list[str] = []

    bad_rows = []
    for i, s in enumerate(df["Peso unitario"].tolist()):
        try:
            v, u = parse_weight(s)
            if v <= 0:
                raise ValueError("Peso <= 0")
            peso_valor.append(v)
            peso_unidad.append(u)
        except Exception as e:
            bad_rows.append((i, s, str(e)))

    if bad_rows:
        # En vez de “inventar” datos, descartamos filas problemáticas.
        bad_idx = [i for i, _, _ in bad_rows]
        df = df.drop(df.index[bad_idx]).copy()
        # Recalcular arrays para df limpio
        peso_valor, peso_unidad = [], []
        for s in df["Peso unitario"].tolist():
            v, u = parse_weight(s)
            peso_valor.append(v)
            peso_unidad.append(u)

    df["peso_valor"] = peso_valor
    df["peso_unidad"] = peso_unidad

    # Crear DB
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as con:
        cur = con.cursor()
        cur.execute("PRAGMA foreign_keys = ON;")
        cur.execute("PRAGMA journal_mode = WAL;")

        # Tabla
        cur.execute(f"""
            CREATE TABLE IF NOT EXISTS {table_name} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                material TEXT NOT NULL,
                tipo TEXT NOT NULL,
                tamano TEXT NOT NULL,
                peso_unitario_texto TEXT NOT NULL,
                peso_valor REAL NOT NULL,
                peso_unidad TEXT NOT NULL CHECK (peso_unidad IN ('kg/m','kg/m²'))
            );
        """)

        # Evitar duplicados exactos (misma combinación)
        cur.execute(f"""
            CREATE UNIQUE INDEX IF NOT EXISTS ux_{table_name}_mt_tamano
            ON {table_name} (material, tipo, tamano);
        """)

        # Índices para búsqueda
        cur.execute(f"CREATE INDEX IF NOT EXISTS ix_{table_name}_material ON {table_name} (material);")
        cur.execute(f"CREATE INDEX IF NOT EXISTS ix_{table_name}_tipo ON {table_name} (tipo);")
        cur.execute(f"CREATE INDEX IF NOT EXISTS ix_{table_name}_tamano ON {table_name} (tamano);")

        # Insert / Upsert
        rows = [
            (
                r["Material"],
                r["Tipo"],
                r["Tamaño"],
                r["Peso unitario"],
                float(r["peso_valor"]),
                r["peso_unidad"],
            )
            for _, r in df.iterrows()
        ]

        cur.executemany(
            f"""
            INSERT INTO {table_name} (material, tipo, tamano, peso_unitario_texto, peso_valor, peso_unidad)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(material, tipo, tamano) DO UPDATE SET
                peso_unitario_texto=excluded.peso_unitario_texto,
                peso_valor=excluded.peso_valor,
                peso_unidad=excluded.peso_unidad;
            """,
            rows,
        )

        con.commit()

    print("OK ✅ Base creada/actualizada")
    print(f"CSV: {csv_path}")
    print(f"DB : {db_path}")
    print(f"Filas insertadas: {len(df)}")


def main():
    parser = argparse.ArgumentParser(description="Crea una SQLite DB desde el CSV de materiales.")
    parser.add_argument(
        "--csv",
        type=str,
        default="materiales_metalurgica_pesos.csv",
        help="Ruta al CSV (default: materiales_metalurgica_pesos.csv)",
    )
    parser.add_argument(
        "--db",
        type=str,
        default="materiales.db",
        help="Ruta a la DB sqlite a crear/actualizar (default: materiales.db)",
    )
    parser.add_argument(
        "--table",
        type=str,
        default="materiales",
        help="Nombre de la tabla (default: materiales)",
    )
    args = parser.parse_args()

    csv_path = Path(args.csv).expanduser().resolve()
    db_path = Path(args.db).expanduser().resolve()
    build_db(csv_path, db_path, table_name=args.table)


if __name__ == "__main__":
    main()
